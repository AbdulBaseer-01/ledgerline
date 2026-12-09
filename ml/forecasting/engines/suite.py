"""Four-engine training pipeline.

Chronology (H = 90 days; origins are 90 days apart, the last one ends on the last day of data):

    | history ... | meta-train origins | validation origins | test origins |
                    O1 .. Ok             2 origins            last 2 origins

For every origin O, a model is trained on days < O only and forecasts O .. O+89.
Those forecasts are out-of-fold: the model never saw the days it is scored on.

1. Candidate selection: every candidate algorithm of every engine is trained at
   the validation origins; each engine keeps the candidate with the lowest pooled
   validation WAPE.
2. Out-of-fold predictions: the selected candidate is also run at every other origin.
3. Super Model: a meta-learner for origin O is fitted on the engines' out-of-fold
   forecasts from origins before O only (whose windows end before O starts), then
   combines the engines' forecasts at O. The meta-learner is chosen on the
   validation origins; the test origins are scored once, at the end.
4. The original model (XGBoost recursive) is re-run at the validation and test
   origins under the same protocol, so every number below compares like with like.
5. Production candidate: lowest validation WAPE. Test metrics are reported, never used to choose.
   The registry promotes it only if it beats the production model by the policy margin.
6. The selected candidates are refitted on all data and saved with metadata,
   empirical prediction intervals and their test-window forecasts.

    python -m forecasting.engines.suite --data data/raw/train.csv --benchmark public
    python -m forecasting.engines.suite --data data/synthetic/retail-s42 --benchmark synthetic
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

from .. import metrics as M
from ..features import MIN_HISTORY, FeatureBuilder
from ..inference import ARTIFACT_FILE
from ..panel import profile_dataset
from .data import SeriesData, from_frame
from .features import FEATURE_DESCRIPTIONS, MIN_ANCHOR
from .models import ENGINES, BaselineXGBRecursive, candidates
from .super import ENGINE_ORDER, META_LEARNERS, SuperForecaster

H = 90
MIN_TRAIN_DAYS = 270
WINDOWS = (7, 14, 30, 60, 90)
BUDGETS = {
    "standard": {"stride": 7, "per_anchor": 6},
    "fast": {"stride": 14, "per_anchor": 4},
}
STACK_FILE = "stack_holdout.npz"
SUITE_FILE = "suite.json"


def stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def plan_origins(T: int, horizon: int = H, max_origins: int = 6) -> list[tuple[int, str]]:
    n = min(max_origins, (T - MIN_ANCHOR - MIN_TRAIN_DAYS) // horizon)
    if n < 4:
        need = MIN_ANCHOR + MIN_TRAIN_DAYS + 4 * horizon
        raise ValueError(f"the four-engine pipeline needs at least {need} days of history, got {T}")
    origins = [T - horizon * (n - i) for i in range(n)]
    n_test, n_val = 2, (2 if n >= 5 else 1)
    roles = ["meta"] * (n - n_test - n_val) + ["validation"] * n_val + ["test"] * n_test
    return list(zip(origins, roles))


def meta_training_origins(origins, o: int, horizon: int = H) -> list[int]:
    """Origins whose whole forecast window ends before `o` starts: the only rows a meta-learner at `o` may use."""
    return [q for q in origins if q + horizon <= o]


def _pool(truth: dict, preds: dict, origins) -> dict:
    return M.all_metrics(np.concatenate([truth[o] for o in origins], axis=1),
                         np.concatenate([preds[o] for o in origins], axis=1))


def _windows(truth: dict, preds: dict, origins) -> dict:
    out = {}
    for w in WINDOWS:
        t = np.vstack([truth[o][:, :w] for o in origins])
        p = np.vstack([preds[o][:, :w] for o in origins])
        tot_t, tot_p = t.sum(axis=1), p.sum(axis=1)
        out[str(w)] = {**M.all_metrics(t, p), "total_wape": M.wape(tot_t, tot_p)}
    return out


def _horizon(truth: dict, preds: dict, origins) -> dict:
    return M.bucket_metrics(np.vstack([truth[o] for o in origins]), np.vstack([preds[o] for o in origins]))


def run_suite(df: pd.DataFrame, out_root: Path, dataset_info: dict, dataset_meta: dict | None = None,
              benchmark: str = "public", version: str | None = None, budget: str = "standard",
              include_baseline: bool = True, log=print, progress=None) -> dict:
    t_start = time.time()
    stamp_ = version or stamp()
    suite = f"suite-{stamp_}"
    out_dir = Path(out_root) / suite
    out_dir.mkdir(parents=True, exist_ok=True)
    progress = progress or (lambda stage, frac: None)
    b = BUDGETS[budget]

    log(f"[{suite}] preparing {len(df):,} rows ({benchmark} benchmark)")
    profile = profile_dataset(df[["date", "store", "item", "sales"]])
    data = from_frame(df, dataset_meta)
    profile["cleaning"] = data.report.as_dict()
    Y, dates, T = data.Y, data.dates, data.n_days
    plan = plan_origins(T)
    origins = [o for o, _ in plan]
    role = dict(plan)
    by_role = {r: [o for o, rr in plan if rr == r] for r in ("meta", "validation", "test")}
    truth = {o: Y[:, o:o + H] for o in origins}
    for o, r in plan:
        log(f"  origin {dates[o].date()} ({r}): train <= {dates[o - 1].date()}, "
            f"forecast {dates[o].date()} .. {dates[o + H - 1].date()}")

    def known_for(o):
        return None if data.known is None else data.known[:, :o + H]

    # ---- work list for progress reporting -------------------------------------------------
    cand_specs = {e: candidates(e, b) for e in ENGINE_ORDER}
    total_steps = (sum(len(c) for c in cand_specs.values()) * len(by_role["validation"])
                   + 3 * (len(origins) - len(by_role["validation"])) + 3
                   + (len(by_role["validation"]) + len(by_role["test"]) if include_baseline else 0))
    done = [0]

    def step(label):
        done[0] += 1
        progress(label, min(done[0] / total_steps, 0.99))

    preds: dict[str, dict[int, np.ndarray]] = {}
    fit_info: dict[str, dict] = {}

    def run(model_id: str, factory, o: int):
        t0 = time.time()
        m = factory().fit(data, o, log)
        p = m.predict(Y[:, :o], dates[:o], H, known=known_for(o))
        if not np.all(np.isfinite(p)):
            raise ValueError(f"{model_id} produced non-finite forecasts from origin {dates[o].date()}")
        preds.setdefault(model_id, {})[o] = p
        fi = fit_info.setdefault(model_id, {"seconds": 0.0, "best_iterations": [], "train_rows": []})
        fi["seconds"] += time.time() - t0
        if getattr(m, "best_iteration", None):
            fi["best_iterations"].append(int(m.best_iteration))
        if getattr(m, "train_rows", None):
            fi["train_rows"].append(int(m.train_rows))
        return m

    # 1. candidate selection on the validation origins
    selected: dict[str, str] = {}
    engine_candidates: dict[str, dict] = {}
    for e in ENGINE_ORDER:
        log(f"  engine {e}: comparing {', '.join(cand_specs[e])}")
        res = {}
        for key, factory in cand_specs[e].items():
            mid = f"{e}/{key}"
            m = None
            for o in by_role["validation"]:
                progress(f"{ENGINES[e]['title']}: {key} @ {dates[o].date()}", min(done[0] / total_steps, 0.99))
                m = run(mid, factory, o)
                step(mid)
            res[key] = {"algorithm": m.algorithm, "description": m.description,
                        "validation": _pool(truth, preds[mid], by_role["validation"]),
                        "folds": {str(dates[o].date()): M.all_metrics(truth[o], preds[mid][o])
                                  for o in by_role["validation"]},
                        "fit_seconds": round(fit_info[mid]["seconds"], 1)}
            log(f"    -> {key}: validation WAPE {res[key]['validation']['wape']:.2f}%")
        selected[e] = min(res, key=lambda k: res[k]["validation"]["wape"])
        engine_candidates[e] = res
        log(f"  engine {e}: selected {selected[e]}")

    # 2. out-of-fold forecasts of the selected candidates at every other origin
    for e in ENGINE_ORDER:
        mid = f"{e}/{selected[e]}"
        for o in origins:
            if o not in preds[mid]:
                progress(f"{ENGINES[e]['title']}: out-of-fold @ {dates[o].date()}", min(done[0] / total_steps, 0.99))
                run(mid, cand_specs[e][selected[e]], o)
                step(mid)
        preds[e] = preds[mid]

    # 3. the original model under the same protocol
    if include_baseline:
        try:
            fb = FeatureBuilder(data.store_ids, data.item_ids)
            day_index = list(range(MIN_HISTORY, T))
            t0 = time.time()
            Xb = fb.build(Y, dates, day_index)
            log(f"  baseline feature matrix {Xb.shape[0]:,} x {Xb.shape[1]} in {time.time() - t0:.0f}s")
            for o in by_role["validation"] + by_role["test"]:
                if o - 56 <= MIN_HISTORY + 30:
                    raise ValueError("not enough history for the baseline at this origin")
                progress(f"Baseline model @ {dates[o].date()}", min(done[0] / total_steps, 0.99))
                run("baseline", lambda: BaselineXGBRecursive(Xb, day_index), o)
                step("baseline")
            del Xb
        except ValueError as exc:
            log(f"  baseline skipped: {exc}")
            preds.pop("baseline", None)

    # 4. Super Model: meta-learners trained on earlier origins only
    def stack_rows(o_list):
        P = np.column_stack([np.concatenate([preds[e][o].ravel() for o in o_list]) for e in ENGINE_ORDER])
        y = np.concatenate([truth[o].ravel() for o in o_list])
        h = np.concatenate([np.tile(np.arange(1, H + 1), Y.shape[0]) for _ in o_list])
        return P, y, h

    meta_res, meta_preds = {}, {}
    scored = by_role["validation"] + by_role["test"]
    meta_windows = {str(dates[o].date()): [str(dates[q].date()) for q in meta_training_origins(origins, o)]
                    for o in scored}
    for key, cls in META_LEARNERS.items():
        mp = {}
        for o in scored:
            prior = meta_training_origins(origins, o)        # forecast windows that ended before o
            P, y, h = stack_rows(prior)
            m = cls().fit(P, y, h)
            Pq, _, hq = stack_rows([o])
            mp[o] = m.predict(Pq, hq).reshape(Y.shape[0], H)
        meta_preds[key] = mp
        meta_res[key] = {"algorithm": cls.algorithm, "description": cls.description,
                         "validation": _pool(truth, mp, by_role["validation"]),
                         "test": _pool(truth, mp, by_role["test"]),
                         "folds": {str(dates[o].date()): M.all_metrics(truth[o], mp[o]) for o in scored}}
        log(f"  super/{key}: validation WAPE {meta_res[key]['validation']['wape']:.2f}%, "
            f"test WAPE {meta_res[key]['test']['wape']:.2f}%")
    meta_sel = min(meta_res, key=lambda k: meta_res[k]["validation"]["wape"])
    preds["super"] = meta_preds[meta_sel]
    log(f"  super: selected meta-learner {meta_sel}")

    # 5. evaluation of every model on identical windows
    models = [m for m in ("baseline", *ENGINE_ORDER, "super") if m in preds]
    evaluation = {}
    for m in models:
        evaluation[m] = {
            "validation": _pool(truth, preds[m], by_role["validation"]),
            "test": _pool(truth, preds[m], by_role["test"]),
            "folds": {str(dates[o].date()): {"role": role[o], **M.all_metrics(truth[o], preds[m][o])}
                      for o in origins if o in preds[m]},
            "by_horizon": _horizon(truth, preds[m], by_role["test"]),
            "windows": _windows(truth, preds[m], by_role["test"]),
        }
    ranking = sorted(models, key=lambda m: evaluation[m]["validation"]["wape"])
    production = ranking[0]
    best_single = min((m for m in models if m != "super"), key=lambda m: evaluation[m]["test"]["wape"])
    sup, bst = evaluation["super"]["test"], evaluation[best_single]["test"]
    verdict = {
        "best_individual_on_test": best_single,
        "super_test_wape": sup["wape"], "best_individual_test_wape": bst["wape"],
        "improvement_points": bst["wape"] - sup["wape"],
        "super_is_better": bool(sup["wape"] < bst["wape"]),
        "statement": (f"The Super Model's test WAPE ({sup['wape']:.2f}%) is "
                      + (f"{bst['wape'] - sup['wape']:.2f} points lower than" if sup["wape"] < bst["wape"]
                         else f"{sup['wape'] - bst['wape']:.2f} points higher than")
                      + f" the best individual model ({best_single}, {bst['wape']:.2f}%)."),
    }
    log(f"  production choice by validation WAPE: {production}; {verdict['statement']}")

    # 6. final refit on all data + intervals + artifacts
    trained_at = datetime.now(timezone.utc).isoformat()
    finals = {}
    for e in ENGINE_ORDER:
        progress(f"{ENGINES[e]['title']}: final fit on all data", min(done[0] / total_steps, 0.99))
        mid = f"{e}/{selected[e]}"
        iters = fit_info[mid]["best_iterations"]
        factory = cand_specs[e][selected[e]]
        is_direct = selected[e] not in ("sarimax", "ets")
        n_est = int(round(np.mean(iters) * 1.05)) if (iters and is_direct and selected[e] != "random_forest") else None
        t0 = time.time()
        finals[e] = (factory(n_estimators=n_est) if is_direct else factory()).fit(data, T, log)
        fit_info[mid]["final_seconds"] = round(time.time() - t0, 1)
        step(f"final {e}")
    P, y, h = stack_rows(origins)
    meta_final = META_LEARNERS[meta_sel]().fit(P, y, h)

    def intervals_for(m, fit_origins, check_origins):
        folds = [(truth[o], preds[m][o]) for o in fit_origins]
        iv = M.fit_intervals(folds)
        cov = M.interval_coverage(folds, iv)
        early = M.fit_intervals([(truth[o], preds[m][o]) for o in fit_origins if o not in check_origins])
        oos = M.interval_coverage([(truth[o], preds[m][o]) for o in check_origins], early)
        return iv, {**cov, "oos_coverage80": oos["coverage80"], "oos_coverage95": oos["coverage95"]}

    origin_meta = [{"origin": str(dates[o].date()), "role": role[o], "train_end": str(dates[o - 1].date()),
                    "test_start": str(dates[o].date()), "test_end": str(dates[o + H - 1].date())} for o in origins]
    val_period = {"start": str(dates[by_role["validation"][0]].date()),
                  "end": str(dates[by_role["validation"][-1] + H - 1].date())}
    test_period = {"start": str(dates[by_role["test"][0]].date()), "end": str(dates[by_role["test"][-1] + H - 1].date())}
    dataset = {**dataset_info, "benchmark": benchmark, "profile": profile}
    training = {"records": int(len(df)), "series": int(data.n_series), "stores": int(len(np.unique(data.store_ids))),
                "items": int(len(np.unique(data.item_ids))), "train_start": str(dates[0].date()),
                "train_end": str(dates[-1].date()), "has_known_covariate": data.known is not None,
                "has_categories": data.category is not None}
    env = {"python": sys.version.split()[0], "platform": platform.platform(), **_versions()}

    def scheme(extra=""):
        return (f"{len(origins)} rolling origins, {H} days each: meta-train {len(by_role['meta'])}, validation "
                f"{len(by_role['validation'])}, test {len(by_role['test'])}. Each origin's model is trained only on "
                f"days before it. {extra}").strip()

    def save(engine, forecaster, meta_extra, iv, cov, holdout_model):
        version = f"{engine}-{stamp_}"
        d = out_dir / engine
        d.mkdir(exist_ok=True)
        bundle = {"forecaster": forecaster, "store_ids": data.store_ids, "item_ids": data.item_ids,
                  "intervals": iv, "version": version}
        if engine == "super":
            bundle["components"] = {e: f"../{e}" for e in ENGINE_ORDER}
        joblib.dump(bundle, d / ARTIFACT_FILE, compress=3)
        np.savez_compressed(d / "holdout.npz", store_ids=data.store_ids, item_ids=data.item_ids,
                            fold_starts=np.array([str(dates[o].date()) for o in by_role["test"]]),
                            truth=np.stack([truth[o] for o in by_role["test"]]).astype(np.float32),
                            pred=np.stack([preds[holdout_model][o] for o in by_role["test"]]).astype(np.float32))
        ev = evaluation[engine]
        meta = {
            "version": version, "suite": suite, "engine": engine, "benchmark": benchmark,
            "model_name": f"{ENGINES[engine]['title'] if engine in ENGINES else 'Super Model'} {stamp_}",
            "trained_at": trained_at, "horizon_days": H, "supported_horizons": list(WINDOWS),
            "duration_seconds": round(time.time() - t_start, 1),
            "validation": {"scheme": scheme(meta_extra.pop("scheme_extra", "")), "folds": origin_meta,
                           "start": val_period["start"], "end": val_period["end"],
                           "test_start": test_period["start"], "test_end": test_period["end"]},
            "metrics": ev["test"], "validation_metrics": ev["validation"], "test_metrics": ev["test"],
            "metrics_by_horizon": ev["by_horizon"], "metrics_by_window": ev["windows"], "folds_metrics": ev["folds"],
            "intervals": iv, "interval_coverage": cov,
            "training": training, "dataset": dataset, "environment": env,
            "production_rank": ranking.index(engine) + 1, "production_selected": production == engine,
            **meta_extra,
        }
        (d / "metadata.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")
        return meta

    saved = {}
    for e in ENGINE_ORDER:
        iv, cov = intervals_for(e, origins, by_role["test"])
        f = finals[e]
        mid = f"{e}/{selected[e]}"
        saved[e] = save(e, f, {
            "title": ENGINES[e]["title"], "summary": ENGINES[e]["summary"],
            "selected_candidate": selected[e], "algorithm": f.algorithm, "description": f.description,
            "params": {**(getattr(f, "params", None) or {}), **({"rounds": f.best_iteration}
                                                                if getattr(f, "best_iteration", None) else {})},
            "features": getattr(f, "features", []),
            "feature_descriptions": {k: FEATURE_DESCRIPTIONS[k] for k in getattr(f, "features", [])},
            "feature_importance": f.importance() if hasattr(f, "importance") else {},
            "comparison": {k: {"algorithm": v["algorithm"], "overall": v["validation"],
                               "folds": list(v["folds"].values()), "by_horizon": {}, "fold_dates": list(v["folds"]),
                               "description": v["description"], "fit_seconds": v["fit_seconds"]}
                           for k, v in engine_candidates[e].items()},
            "fit": fit_info[mid],
            "leakage_guard": "Features for a forecast from origin a use sales on days < a only; candidate "
                             "selection uses validation origins, test origins are scored once.",
        }, iv, cov, e)
        log(f"  saved {saved[e]['version']}")
    sup_iv, sup_cov = intervals_for("super", scored, by_role["test"])
    saved["super"] = save("super", SuperForecaster(meta_final, {e: f"../{e}" for e in ENGINE_ORDER}), {
        "title": "Super Model", "summary": "Stacking ensemble that learns how to combine the three specialists.",
        "selected_candidate": meta_sel, "algorithm": f"Stacking ensemble ({META_LEARNERS[meta_sel].algorithm})",
        "description": META_LEARNERS[meta_sel].description, "params": {"weights": meta_final.weights()},
        "weights": meta_final.weights(),
        "components": {e: saved[e]["version"] for e in ENGINE_ORDER},
        "comparison": {k: {"algorithm": v["algorithm"], "overall": v["validation"], "test": v["test"],
                           "folds": [v["folds"][str(dates[o].date())] for o in by_role["validation"]],
                           "by_horizon": {}, "fold_dates": [str(dates[o].date()) for o in by_role["validation"]],
                           "description": v["description"]} for k, v in meta_res.items()},
        "feature_importance": {}, "verdict": verdict,
        "scheme_extra": "The meta-learner for an origin is fitted on the engines' out-of-fold forecasts from "
                        "earlier origins only; the deployed meta-learner is refitted on all of them.",
        "leakage_guard": "Meta-learner rows are out-of-fold engine forecasts whose windows ended before the "
                         "origin being predicted.",
    }, sup_iv, sup_cov, "super")
    log(f"  saved {saved['super']['version']}")

    # stacked test/validation forecasts for the comparison views
    np.savez_compressed(out_dir / STACK_FILE, store_ids=data.store_ids, item_ids=data.item_ids,
                        origins=np.array([str(dates[o].date()) for o in scored]),
                        roles=np.array([role[o] for o in scored]),
                        truth=np.stack([truth[o] for o in scored]).astype(np.float32),
                        **{m: np.stack([preds[m][o] for o in scored]).astype(np.float32) for m in models})
    suite_meta = {
        "suite": suite, "benchmark": benchmark, "created_at": trained_at,
        "duration_seconds": round(time.time() - t_start, 1), "budget": budget, "horizon_days": H,
        "dataset": {k: v for k, v in dataset.items() if k != "profile"}, "profile": profile, "training": training,
        "origins": origin_meta, "validation_period": val_period, "test_period": test_period,
        "engines": {e: {"title": ENGINES[e]["title"], "summary": ENGINES[e]["summary"], "selected": selected[e],
                        "version": saved[e]["version"], "candidates": engine_candidates[e]} for e in ENGINE_ORDER},
        "super": {"version": saved["super"]["version"], "selected": meta_sel, "candidates": meta_res,
                  "weights": meta_final.weights(), "training_windows": meta_windows},
        "evaluation": evaluation, "ranking_by_validation": ranking,
        "production": {"selected": production,
                       "rule": "Lowest pooled validation WAPE among the original model, the three engines and "
                               "the Super Model. Test metrics are reported only. When the suite is registered, "
                               "this model replaces production only if the promotion policy's margin is met "
                               "(forecasting.engines.policy)."},
        "verdict": verdict, "environment": env,
        "versions": {m: saved[m]["version"] for m in saved},
    }
    (out_dir / SUITE_FILE).write_text(json.dumps(suite_meta, indent=2, default=str), encoding="utf-8")
    write_report(suite_meta, out_dir / "evaluation_report.md")
    progress("done", 1.0)
    log(f"[{suite}] done in {suite_meta['duration_seconds']:.0f}s -> {out_dir}")
    return suite_meta


def _versions() -> dict:
    out = {}
    for mod in ("numpy", "pandas", "sklearn", "xgboost", "lightgbm", "catboost", "statsmodels"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001
            out[mod] = None
    return out


LABELS = {"baseline": "Original model (XGBoost recursive)", "seasonal": "Engine 01: Seasonal",
          "trend": "Engine 02: Trend", "product": "Engine 03: Product", "super": "Engine 04: Super Model"}


def write_report(s: dict, path: Path) -> None:
    ev = s["evaluation"]
    lines = [f"# Four-engine evaluation: {s['suite']}", "",
             f"Benchmark: **{s['benchmark']}** · dataset: {s['dataset'].get('name')} · "
             f"{s['training']['records']:,} rows, {s['training']['series']} series, "
             f"{s['training']['train_start']} .. {s['training']['train_end']} · {s['duration_seconds']:.0f}s", "",
             "## Origins", ""]
    lines += [f"- {o['role']}: train <= {o['train_end']}, forecast {o['test_start']} .. {o['test_end']}"
              for o in s["origins"]]
    lines += ["", "## Engines: candidate comparison (validation WAPE %)", ""]
    for e, info in s["engines"].items():
        cands = ", ".join(f"{k} {v['validation']['wape']:.2f}" + (" (selected)" if k == info["selected"] else "")
                          for k, v in info["candidates"].items())
        lines.append(f"- **{info['title']}**: {cands}")
    sc = s["super"]["candidates"]
    lines.append("- **Super Model meta-learners**: " + ", ".join(
        f"{k} {v['validation']['wape']:.2f}" + (" (selected)" if k == s["super"]["selected"] else "")
        for k, v in sc.items()))
    lines += ["", "## All models on identical windows", "",
              "| Model | Validation WAPE % | Test WAPE % | Test sMAPE % | Test MAE | Test RMSE | Test bias % |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for m in s["ranking_by_validation"]:
        v, t = ev[m]["validation"], ev[m]["test"]
        mark = " **(production)**" if m == s["production"]["selected"] else ""
        lines.append(f"| {LABELS[m]}{mark} | {v['wape']:.2f} | {t['wape']:.2f} | {t['smape']:.2f} | {t['mae']:.2f} | "
                     f"{t['rmse']:.2f} | {t['bias']:+.2f} |")
    lines += ["", f"Production rule: {s['production']['rule']}", "", f"**Verdict:** {s['verdict']['statement']}", "",
              "## Super Model weights", ""]
    for e, w in s["super"]["weights"].items():
        lines.append(f"- {e}: base {w['base']:.3f}, change per 90 days of horizon {w['per_90_days']:+.3f}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    from ..datasets import load_dataset
    from ..train import DEFAULT_DATASET_INFO, file_sha256
    ap = argparse.ArgumentParser(description="Train and evaluate the four-engine architecture")
    ap.add_argument("--data", required=True, help="a CSV (date, store, item, sales) or a generated dataset folder")
    ap.add_argument("--out", default="ml/artifacts")
    ap.add_argument("--benchmark", choices=["public", "synthetic", "business"], required=True)
    ap.add_argument("--budget", choices=list(BUDGETS), default="standard")
    ap.add_argument("--no-baseline", action="store_true")
    a = ap.parse_args(argv)
    path = Path(a.data)
    df, meta = load_dataset(path)
    if path.is_dir():
        info = {"name": meta.get("name"), "source": f"Generated by forecasting.datasets ({meta.get('generator')})",
                "retrieved_from": str(path), "synthetic": True, "kind": meta.get("kind"), "key": path.name,
                "sha256": meta.get("files", {}).get("sales.csv", {}).get("sha256")}
    else:
        info = {**DEFAULT_DATASET_INFO, "file": str(path), "sha256": file_sha256(path),
                "key": "public" if a.benchmark == "public" else None}
    s = run_suite(df, Path(a.out), info, meta, benchmark=a.benchmark, budget=a.budget,
                  include_baseline=not a.no_baseline)
    print(json.dumps({"suite": s["suite"], "production": s["production"]["selected"], "verdict": s["verdict"],
                      "test_wape": {m: round(v["test"]["wape"], 2) for m, v in s["evaluation"].items()}}, indent=2))


if __name__ == "__main__":
    main()
