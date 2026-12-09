"""Independent benchmark: nested rolling-origin evaluation of every forecasting model.

This protocol is separate from the six-window suite in ``engines/suite.py``. It
re-fits every candidate at its own origins, re-makes every selection itself and
never reads a suite's results.

Origins
    Forecast origins are calendar-quarter starts (1 Jan, 1 Apr, 1 Jul, 1 Oct), from
    the first one with enough history for the engines up to the last whose 90-day
    window fits in the data. At every origin o each model is fitted on days < o
    only (an expanding window) and forecasts o .. o+89.

Nesting, for every outer test origin t
    validation origins V(t)  the two most recent origins whose windows end before t
    meta origins M(v)        origins whose windows end before v (meta-learner rows)

    Level 0, inside each fit (days < origin):
        boosting rounds by early stopping on the last 56 days before the origin;
        meta-learner penalties by cross-validation on the meta-training rows.
    Level 1, on V(t) only:
        A. hyperparameters of the simple baselines (season length, averaging window)
        B. each engine's algorithm (lowest pooled validation WAPE of its candidates)
        C. the Super Model's meta-learner (each fitted on M(v), scored at v in V(t))
        D. the production model, by the promotion policy (engines/policy.py)
    Level 2, the test window t .. t+89:
        scored once, after every choice above is fixed. Nothing measured on it
        feeds back into any later choice except through the policy's incumbent,
        which is itself a validation-only decision.

    python -m forecasting.benchmark --data ../data/raw/train.csv --benchmark public
    python -m forecasting.benchmark --data ../data/synthetic/retail-s42 --benchmark synthetic
    python -m forecasting.benchmark --report    # rebuild the combined report from saved results
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import metrics as M
from .engines.data import SeriesData, from_frame
from .engines.features import MIN_ANCHOR
from .engines.models import ENGINES, BaselineXGBRecursive, EtsTopDown, SarimaxTopDown, candidates
from .engines.policy import PolicyConfig, decide
from .engines.super import ENGINE_ORDER, META_LEARNERS
from .features import MIN_HISTORY, FeatureBuilder

H = 90
MIN_TRAIN_DAYS = 270                # as in the suite: an engine needs a year of history plus 270 days of anchors
N_VALIDATION = 2
MIN_META = 1
BUDGET = {"stride": 7, "per_anchor": 6}      # the suite's standard budget
BOOTSTRAP_REPS = 2000
BLOCK_DAYS = 7
ML_DIR = Path(__file__).resolve().parent.parent
REPO_DIR = ML_DIR.parent
CACHE_ROOT = ML_DIR / "artifacts" / "benchmark"
REPORT_ROOT = ML_DIR / "reports" / "benchmark"

SEASONS = {1: "Q1 Jan-Mar", 4: "Q2 Apr-Jun", 7: "Q3 Jul-Sep", 10: "Q4 Oct-Dec"}
SIMPLE = {
    "naive": {"last": None},
    "seasonal_naive": {"m7": 7, "m364": 364},
    "moving_average": {"w7": 7, "w14": 14, "w28": 28, "w56": 56, "w91": 91},
}
SIMPLE_TEXT = {
    "naive": "Every forecast day equals the last observed day.",
    "seasonal_naive": "Each forecast day equals the same weekday one week earlier (m7) or the same day 364 days "
                      "earlier (m364); m is chosen on validation.",
    "moving_average": "Flat forecast at the mean of the last w days; w in {7, 14, 28, 56, 91} chosen on validation.",
}
MODELS = ("naive", "seasonal_naive", "moving_average", "baseline", *ENGINE_ORDER, "super")
PRODUCTION_CANDIDATES = ("baseline", *ENGINE_ORDER, "super")      # what the platform can deploy
PROCEDURES = ("policy", "lowest_validation")                       # selection procedures, scored as models
LABELS = {"naive": "Naive", "seasonal_naive": "Seasonal naive", "moving_average": "Moving average",
          "baseline": "Original XGBoost", "seasonal": "Seasonal engine", "trend": "Trend engine",
          "product": "Product engine", "super": "Super Model",
          "policy": "Policy choice (margin)", "lowest_validation": "Lowest-validation choice"}


# ---------------------------------------------------------------------------------------------------------------
# protocol
# ---------------------------------------------------------------------------------------------------------------
def quarter_origins(dates: pd.DatetimeIndex, horizon: int = H) -> list[int]:
    first = MIN_ANCHOR + MIN_TRAIN_DAYS
    return [i for i, d in enumerate(dates)
            if d.day == 1 and d.month in SEASONS and i >= first and i + horizon <= len(dates)]


def plan(grid: list[int], horizon: int = H, n_val: int = N_VALIDATION, min_meta: int = MIN_META) -> list[dict]:
    """Outer test origins with their validation and meta-training origins (all windows end before t)."""
    out = []
    for t in grid:
        prior = [g for g in grid if g + horizon <= t]
        if len(prior) < n_val:
            continue
        val = prior[-n_val:]
        meta = {v: [g for g in grid if g + horizon <= v] for v in val}
        if len(meta[val[0]]) < min_meta:
            continue
        out.append({"test": t, "validation": val, "meta": meta, "meta_test": prior})
    if not out:
        raise ValueError("not enough history for one nested test window: need at least "
                         f"{n_val + min_meta + 1} quarter-start origins after day {MIN_ANCHOR + MIN_TRAIN_DAYS}")
    return out


def check_plan(tests: list[dict], horizon: int = H) -> None:
    """The invariants the protocol promises; raises if any is broken."""
    for s in tests:
        t = s["test"]
        for v in s["validation"]:
            assert v + horizon <= t, "validation window overlaps the test window"
            for q in s["meta"][v]:
                assert q + horizon <= v, "meta-training window overlaps a validation window"
        for q in s["meta_test"]:
            assert q + horizon <= t, "meta-training window overlaps the test window"


def needed(tests: list[dict]) -> dict[int, set[str]]:
    """Which model forecasts are needed at which origin."""
    need: dict[int, set[str]] = {}
    engine_ids = {f"{e}/{k}" for e in ENGINE_ORDER for k in candidates(e, BUDGET)}
    simple_ids = {f"{f}/{k}" for f, vs in SIMPLE.items() for k in vs}
    for s in tests:
        for o in s["meta_test"] + [s["test"]]:
            need.setdefault(o, set()).update(engine_ids)
        for o in s["validation"] + [s["test"]]:
            need[o].update(simple_ids | {"baseline/xgboost_recursive"})
    return need


# ---------------------------------------------------------------------------------------------------------------
# forecasts (expensive, cached)
# ---------------------------------------------------------------------------------------------------------------
def simple_forecast(Y_hist: np.ndarray, family: str, param, horizon: int = H) -> np.ndarray:
    n = Y_hist.shape[1]
    if family == "naive":
        return np.repeat(Y_hist[:, -1:], horizon, axis=1).astype(float)
    if family == "seasonal_naive":
        idx = [n - param + (h % param) for h in range(horizon)]
        return Y_hist[:, idx].astype(float)
    if family == "moving_average":
        return np.repeat(Y_hist[:, -param:].mean(axis=1, keepdims=True), horizon, axis=1)
    raise KeyError(family)


def _fname(model_id: str) -> str:
    return model_id.replace("/", "__") + ".npy"


class ForecastCache:
    def __init__(self, root: Path, dates: pd.DatetimeIndex):
        self.root, self.dates = Path(root), dates
        self.timings_file = self.root / "timings.json"
        self.timings = json.loads(self.timings_file.read_text()) if self.timings_file.exists() else {}

    def path(self, o: int, model_id: str) -> Path:
        return self.root / str(self.dates[o].date()) / _fname(model_id)

    def has(self, o, model_id) -> bool:
        return self.path(o, model_id).exists()

    def get(self, o, model_id) -> np.ndarray:
        return np.load(self.path(o, model_id)).astype(float)

    def put(self, o, model_id, pred: np.ndarray, seconds: float) -> None:
        p = self.path(o, model_id)
        p.parent.mkdir(parents=True, exist_ok=True)
        np.save(p, pred.astype(np.float32))
        self.timings.setdefault(str(self.dates[o].date()), {})[model_id] = round(seconds, 2)
        self.timings_file.write_text(json.dumps(self.timings, indent=1, sort_keys=True))


def fit_predict(data: SeriesData, model_id: str, o: int, baseline_X=None, log=print) -> np.ndarray:
    family, key = model_id.split("/")
    Y, dates = data.Y, data.dates
    known = None if data.known is None else data.known[:, :o + H]
    if family in SIMPLE:
        return simple_forecast(Y[:, :o], family, SIMPLE[family][key])
    if family == "baseline":
        X, day_index = baseline_X()
        m = BaselineXGBRecursive(X, day_index).fit(data, o, log)
    else:
        m = candidates(family, BUDGET)[key]().fit(data, o, log)
    p = m.predict(Y[:, :o], dates[:o], H, known=known)
    if not np.all(np.isfinite(p)):
        raise ValueError(f"{model_id} produced non-finite forecasts at {dates[o].date()}")
    return p


def run_forecasts(data: SeriesData, tests: list[dict], cache: ForecastCache, log=print) -> None:
    need = needed(tests)
    todo = [(o, m) for o in sorted(need) for m in sorted(need[o]) if not cache.has(o, m)]
    log(f"  {sum(len(v) for v in need.values())} forecasts needed, {len(todo)} not cached yet")
    Xb = {}

    def baseline_X():
        if "X" not in Xb:
            day_index = list(range(MIN_HISTORY, data.n_days))
            t0 = time.time()
            Xb["X"] = (FeatureBuilder(data.store_ids, data.item_ids).build(data.Y, data.dates, day_index), day_index)
            log(f"    original-model feature matrix built in {time.time() - t0:.0f}s")
        return Xb["X"]

    t_all = time.time()
    for i, (o, mid) in enumerate(todo, 1):
        t0 = time.time()
        p = fit_predict(data, mid, o, baseline_X, log=lambda *_: None)
        cache.put(o, mid, p, time.time() - t0)
        log(f"    [{i}/{len(todo)}] {data.dates[o].date()} {mid}: {time.time() - t0:.0f}s "
            f"(elapsed {(time.time() - t_all) / 60:.0f} min)")


# ---------------------------------------------------------------------------------------------------------------
# selection and evaluation (cheap, deterministic, from cached forecasts only)
# ---------------------------------------------------------------------------------------------------------------
def _stack(preds_at, truth, origins, n):
    """Meta-learner rows: engine forecasts, actuals (None when truth is None) and horizon step."""
    P = np.column_stack([np.concatenate([preds_at(e, o).ravel() for o in origins]) for e in ENGINE_ORDER])
    y = None if truth is None else np.concatenate([truth[o].ravel() for o in origins])
    h = np.concatenate([np.tile(np.arange(1, H + 1), n) for _ in origins])
    return P, y, h


def _scores(truth, pred: dict[int, np.ndarray], origins) -> dict:
    """Pooled validation WAPE and the WAPE of each window, the inputs every level-1 choice uses."""
    return {"wape": M.wape(np.concatenate([truth[o] for o in origins], axis=1),
                           np.concatenate([pred[o] for o in origins], axis=1)),
            "windows": [M.wape(truth[o], pred[o]) for o in origins]}


def select_and_forecast(data: SeriesData, tests: list[dict], cache: ForecastCache,
                        policy: PolicyConfig = PolicyConfig(), initial_incumbent: str = "baseline"):
    """Make every level-1 choice for every test origin, from validation windows only.

    Returns (records, forecasts) where forecasts[model][t] is the (n_series, H) test forecast.
    Truth for a test window is only read after all of that window's choices are made.
    """
    Y, dates, n = data.Y, data.dates, data.n_series
    get = cache.get
    records, fc = [], {m: {} for m in (*MODELS, *PROCEDURES)}
    incumbent = initial_incumbent
    for s in tests:
        t, V = s["test"], s["validation"]
        # actuals of windows that end before t: everything level 1 may look at
        truth = {o: Y[:, o:o + H].astype(float) for o in s["meta_test"]}
        rec = {"test_origin": str(dates[t].date()), "season": SEASONS[dates[t].month],
               "train_cutoff": str(dates[t - 1].date()),
               "test_period": [str(dates[t].date()), str(dates[t + H - 1].date())],
               "validation_windows": [[str(dates[v].date()), str(dates[v + H - 1].date())] for v in V],
               "meta_training_windows": {str(dates[v].date()): [str(dates[q].date()) for q in s["meta"][v]] for v in V},
               "final_meta_training_windows": [str(dates[q].date()) for q in s["meta_test"]]}

        # A. hyperparameters of the simple baselines
        hp = {}
        for fam, variants in SIMPLE.items():
            sc = {k: _scores(truth, {v: get(v, f"{fam}/{k}") for v in V}, V) for k in variants}
            hp[fam] = min(sc, key=lambda k: sc[k]["wape"])
            rec.setdefault("hyperparameters", {})[fam] = {"selected": hp[fam], "validation_wape":
                                                         {k: v["wape"] for k, v in sc.items()}}
        # B. engine algorithms
        algo = {}
        for e in ENGINE_ORDER:
            sc = {k: _scores(truth, {v: get(v, f"{e}/{k}") for v in V}, V) for k in candidates(e, BUDGET)}
            algo[e] = min(sc, key=lambda k: sc[k]["wape"])
            rec.setdefault("engine_algorithms", {})[e] = {"selected": algo[e], "validation_wape":
                                                         {k: v["wape"] for k, v in sc.items()}}

        def eng(e, o):
            return get(o, f"{e}/{algo[e]}")

        # C. meta-learner: fitted on M(v), scored at v
        meta_val, meta_sc = {}, {}
        for key, cls in META_LEARNERS.items():
            vp = {}
            for v in V:
                P, y, h = _stack(eng, truth, s["meta"][v], n)
                Pv, _, hv = _stack(eng, None, [v], n)
                vp[v] = cls().fit(P, y, h).predict(Pv, hv).reshape(n, H)
            meta_val[key], meta_sc[key] = vp, _scores(truth, vp, V)
        meta_sel = min(meta_sc, key=lambda k: meta_sc[k]["wape"])
        rec["meta_learner"] = {"selected": meta_sel, "validation_wape": {k: v["wape"] for k, v in meta_sc.items()}}

        # D. production choice, validation only
        val_preds = {"baseline": {v: get(v, "baseline/xgboost_recursive") for v in V},
                     **{e: {v: eng(e, v) for v in V} for e in ENGINE_ORDER}, "super": meta_val[meta_sel]}
        validation = {m: _scores(truth, val_preds[m], V) for m in PRODUCTION_CANDIDATES}
        dec = decide(validation, incumbent, policy)
        low = decide(validation, None, policy)
        rec["validation"] = validation
        rec["policy_decision"] = dec
        rec["lowest_validation_choice"] = low["selected"]
        incumbent = dec["selected"]

        # final forecasts at t, all choices fixed
        P, y, h = _stack(eng, truth, s["meta_test"], n)
        Pt, _, ht = _stack(eng, None, [t], n)
        super_t = META_LEARNERS[meta_sel]().fit(P, y, h).predict(Pt, ht).reshape(n, H)
        fc["super"][t] = super_t
        fc["baseline"][t] = get(t, "baseline/xgboost_recursive")
        for e in ENGINE_ORDER:
            fc[e][t] = eng(e, t)
        for fam in SIMPLE:
            fc[fam][t] = get(t, f"{fam}/{hp[fam]}")
        fc["policy"][t] = fc[dec["selected"]][t]
        fc["lowest_validation"][t] = fc[low["selected"]][t]
        records.append(rec)
    return records, fc


def _wins(a, b):
    return int(np.sum(np.asarray(a) < np.asarray(b)))


def _block_bootstrap(truth: list[np.ndarray], pa: list[np.ndarray], pb: list[np.ndarray], reps: int = BOOTSTRAP_REPS,
                     seed: int = 0) -> list[float]:
    """95% percentile interval of the pooled WAPE difference a - b, resampling 7-day blocks of all series.

    Covers day-to-day sampling noise within the test windows only, not refitting randomness
    or periods outside them.
    """
    ea, eb, yy = [], [], []
    for y, a, b in zip(truth, pa, pb):
        for s in range(0, y.shape[1], BLOCK_DAYS):
            sl = slice(s, s + BLOCK_DAYS)
            ea.append(np.abs(y[:, sl] - a[:, sl]).sum())
            eb.append(np.abs(y[:, sl] - b[:, sl]).sum())
            yy.append(np.abs(y[:, sl]).sum())
    ea, eb, yy = map(np.asarray, (ea, eb, yy))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(yy), size=(reps, len(yy)))
    den = yy[idx].sum(axis=1)
    d = 100 * (ea[idx].sum(axis=1) - eb[idx].sum(axis=1)) / np.where(den > 0, den, np.nan)
    return [float(np.nanpercentile(d, 2.5)), float(np.nanpercentile(d, 97.5))]


def _metrics(y, p) -> dict:
    m = M.all_metrics(y, p)
    return {k: (v if np.isfinite(v) else None) for k, v in m.items()}


def evaluate(data: SeriesData, tests: list[dict], fc: dict) -> dict:
    """Scores on the test windows. Called after every selection is final."""
    Y, dates = data.Y, data.dates
    T = [s["test"] for s in tests]
    truth = {t: Y[:, t:t + H].astype(float) for t in T}
    models = [m for m in (*MODELS, *PROCEDURES) if fc[m]]
    out = {"pooled": {}, "by_window": {}, "by_horizon": {}, "by_season": {}, "per_series": {}, "paired": {}}
    cat = {m: np.concatenate([fc[m][t] for t in T], axis=1) for m in models}
    ycat = np.concatenate([truth[t] for t in T], axis=1)
    stacked_y = np.vstack([truth[t] for t in T])
    for m in models:
        out["pooled"][m] = _metrics(ycat, cat[m])
        out["by_window"][m] = {str(dates[t].date()): _metrics(truth[t], fc[m][t]) for t in T}
        out["by_horizon"][m] = {k: {kk: (vv if np.isfinite(vv) else None) for kk, vv in v.items()}
                                for k, v in M.bucket_metrics(stacked_y, np.vstack([fc[m][t] for t in T])).items()}
        out["by_season"][m] = {}
        for t in T:
            out["by_season"][m].setdefault(SEASONS[dates[t].month], []).append(t)
        out["by_season"][m] = {k: _metrics(np.concatenate([truth[t] for t in ts], axis=1),
                                           np.concatenate([fc[m][t] for t in ts], axis=1))
                               for k, ts in out["by_season"][m].items()}

    # per series: WAPE over all test days of the series; undefined when it sold nothing in them
    tot_y = np.abs(ycat).sum(axis=1)
    defined = tot_y > 0
    zero_windows = int(sum(int(np.sum(truth[t].sum(axis=1) == 0)) for t in T))
    per = {m: np.where(defined, 100 * np.abs(ycat - cat[m]).sum(axis=1) / np.where(defined, tot_y, 1), np.nan)
           for m in models}
    compared = list(MODELS)
    best = np.nanargmin(np.column_stack([per[m] for m in compared])[defined], axis=1)
    for m in models:
        v = per[m][defined]
        out["per_series"][m] = {"median": float(np.median(v)), "p25": float(np.percentile(v, 25)),
                                "p75": float(np.percentile(v, 75)), "p90": float(np.percentile(v, 90)),
                                "mean": float(v.mean()),
                                "best_on_series": int(np.sum(best == compared.index(m))) if m in compared else None}
    out["zero_demand"] = {"series": int(data.n_series), "series_with_undefined_wape": int((~defined).sum()),
                          "series_windows": int(data.n_series * len(T)),
                          "series_windows_with_no_demand": zero_windows,
                          "zero_demand_day_share": float(np.mean(ycat == 0))}

    pairs = [(m, "baseline") for m in models if m != "baseline"]
    pairs += [("super", e) for e in (*ENGINE_ORDER, "seasonal_naive", "moving_average")]
    pairs += [("policy", "lowest_validation")]
    for a, b in pairs:
        wa = [out["by_window"][a][str(dates[t].date())]["wape"] for t in T]
        wb = [out["by_window"][b][str(dates[t].date())]["wape"] for t in T]
        diffs = [x - y for x, y in zip(wa, wb)]
        sa = per[a][defined] - per[b][defined]
        out["paired"][f"{a}-vs-{b}"] = {
            "pooled_wape_difference": out["pooled"][a]["wape"] - out["pooled"][b]["wape"],
            "window_differences": diffs, "windows_a_better": _wins(wa, wb), "windows": len(T),
            "series_a_better": int(np.sum(sa < 0)), "series_compared": int(defined.sum()),
            "week_block_bootstrap_95": _block_bootstrap([truth[t] for t in T], [fc[a][t] for t in T],
                                                        [fc[b][t] for t in T]),
        }
    return out


def selection_summary(records: list[dict], ev: dict, tests: list[dict], dates) -> dict:
    """How often each choice was made, and how optimistic validation scores were for the chosen models."""
    count = lambda xs: dict(sorted(((x, xs.count(x)) for x in set(xs)), key=lambda kv: -kv[1]))  # noqa: E731
    by_w = ev["by_window"]
    gaps = {m: [] for m in PRODUCTION_CANDIDATES}
    regret = []
    for r, s in zip(records, tests):
        d = str(dates[s["test"]].date())
        for m in PRODUCTION_CANDIDATES:
            gaps[m].append(by_w[m][d]["wape"] - r["validation"][m]["wape"])
        best_test = min(PRODUCTION_CANDIDATES, key=lambda m: by_w[m][d]["wape"])
        regret.append({"test_origin": d, "policy": r["policy_decision"]["selected"],
                       "lowest_validation": r["lowest_validation_choice"], "best_on_this_test_window": best_test,
                       "policy_regret_points": by_w["policy"][d]["wape"] - by_w[best_test][d]["wape"]})
    return {
        "engine_algorithms": {e: count([r["engine_algorithms"][e]["selected"] for r in records]) for e in ENGINE_ORDER},
        "meta_learner": count([r["meta_learner"]["selected"] for r in records]),
        "hyperparameters": {f: count([r["hyperparameters"][f]["selected"] for r in records]) for f in SIMPLE},
        "policy": count([r["policy_decision"]["selected"] for r in records]),
        "policy_outcomes": count([r["policy_decision"]["outcome"] for r in records]),
        "lowest_validation": count([r["lowest_validation_choice"] for r in records]),
        "test_minus_validation_wape": {m: float(np.mean(g)) for m, g in gaps.items()},
        "hindsight": regret,
    }


# ---------------------------------------------------------------------------------------------------------------
# provenance and configuration
# ---------------------------------------------------------------------------------------------------------------
def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def code_fingerprint() -> str:
    h = hashlib.sha256()
    for p in sorted((ML_DIR / "forecasting").rglob("*.py")):
        h.update(p.relative_to(ML_DIR).as_posix().encode())
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def model_configurations() -> dict:
    from .engines.estimators import ESTIMATORS
    from .models import XGBRecursive
    eng = {}
    for e in ENGINE_ORDER:
        eng[e] = {}
        for k, f in candidates(e, BUDGET).items():
            m = f()
            if isinstance(m, SarimaxTopDown):
                cfg = {"order": m.ORDER, "seasonal_order": m.SEASONAL, "window_days": m.WINDOW}
            elif isinstance(m, EtsTopDown):
                cfg = {"trend": "additive damped", "season": "multiplicative, 7 days", "window_days": m.WINDOW}
            else:
                cfg = {"estimator": m.estimator_key, "params": ESTIMATORS[m.estimator_key].default_params(),
                       "features": m.requested, "anchor_stride_days": m.stride, "horizons_per_anchor": m.per_anchor,
                       "rounds": "early stopping on the last 56 days before the origin (100-round patience)"}
            eng[e][k] = {"algorithm": m.algorithm, **cfg}
    return {
        "simple_baselines": {f: {"variants": {k: v for k, v in vs.items()}, "description": SIMPLE_TEXT[f]}
                             for f, vs in SIMPLE.items()},
        "original_model": {"algorithm": BaselineXGBRecursive.algorithm, "params": XGBRecursive.DEFAULT_PARAMS,
                           "rounds": "early stopping on the last 56 days before the origin"},
        "engines": eng,
        "meta_learners": {k: {"algorithm": c.algorithm, "description": c.description}
                          for k, c in META_LEARNERS.items()},
        "known_covariate": "Where a dataset has a known-in-advance event column, models see its planned values "
                           "for the forecast days (assumed perfectly known in advance).",
    }


def _env() -> dict:
    out = {"python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "pandas", "sklearn", "xgboost", "lightgbm", "catboost", "statsmodels"):
        try:
            out[mod] = __import__(mod).__version__
        except Exception:  # noqa: BLE001
            out[mod] = None
    return out


def _clean(o):
    if isinstance(o, dict):
        return {str(k): _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    if isinstance(o, (np.floating, float)):
        return None if not np.isfinite(o) else float(o)
    if isinstance(o, np.integer):
        return int(o)
    return o


# ---------------------------------------------------------------------------------------------------------------
# entry points
# ---------------------------------------------------------------------------------------------------------------
def load(path: Path, benchmark: str) -> tuple[SeriesData, dict]:
    from .datasets import load_dataset
    from .train import DEFAULT_DATASET_INFO
    df, meta = load_dataset(path)
    if path.is_dir():
        sales = path.resolve() / "sales.csv"
        info = {"key": path.name, "name": meta.get("name"), "synthetic": True, "kind": meta.get("kind"),
                "seed": meta.get("seed"), "label": (meta.get("provenance") or {}).get("label")
                or "SYNTHETIC: generated by a simulator, not observed sales",
                "source": f"Generated by forecasting.datasets ({meta.get('generator')})",
                "file": sales.relative_to(REPO_DIR).as_posix(), "sha256": file_sha256(sales)}
    else:
        info = {**DEFAULT_DATASET_INFO, "key": "public", "synthetic": False,
                "file": path.resolve().relative_to(REPO_DIR).as_posix(), "sha256": file_sha256(path)}
    info["benchmark"] = benchmark
    return from_frame(df, meta), info


def run(path: Path, benchmark: str, policy: PolicyConfig = PolicyConfig(), cache_root: Path = CACHE_ROOT,
        report_root: Path = REPORT_ROOT, forecasts_only: bool = False, log=print) -> dict | None:
    t0 = time.time()
    data, info = load(Path(path), benchmark)
    dates = data.dates
    tests = plan(quarter_origins(dates))
    check_plan(tests)
    key = info["key"]
    cache = ForecastCache(Path(cache_root) / key, dates)
    log(f"[benchmark {key}] {data.n_series} series, {dates[0].date()} .. {dates[-1].date()}, "
        f"{len(tests)} outer test windows")
    run_forecasts(data, tests, cache, log)
    if forecasts_only:
        return None
    records, fc = select_and_forecast(data, tests, cache, policy)
    ev = evaluate(data, tests, fc)
    res = {
        "dataset": info, "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "protocol": {
            "horizon_days": H, "origins": "calendar-quarter starts", "n_validation_windows": N_VALIDATION,
            "min_meta_windows": MIN_META, "first_origin_needs_days": MIN_ANCHOR + MIN_TRAIN_DAYS,
            "training": "expanding window: every fit uses all days before its origin",
            "origins_used": [str(dates[o].date()) for o in sorted(needed(tests))],
            "policy": {**policy.__dict__, "rule": policy.describe(), "initial_incumbent": "baseline"},
        },
        "data": {"series": int(data.n_series), "start": str(dates[0].date()), "end": str(dates[-1].date()),
                 "days": int(data.n_days), "has_known_covariate": data.known is not None},
        "tests": records, "evaluation": ev,
        "selection": selection_summary(records, ev, tests, dates),
        "configurations": model_configurations(),
        "reproducibility": {"code_fingerprint": code_fingerprint(), "environment": _env(),
                            "forecast_cache": cache.root.relative_to(REPO_DIR).as_posix(),
                            "fit_seconds": cache.timings, "bootstrap": {"reps": BOOTSTRAP_REPS, "seed": 0,
                                                                         "block_days": BLOCK_DAYS},
                            "command": f"python -m forecasting.benchmark --data "
                                       f"{info['file'].replace('data/', '../data/', 1)} --benchmark {benchmark}"},
    }
    res = _clean(res)
    out = Path(report_root) / key
    out.mkdir(parents=True, exist_ok=True)
    (out / "benchmark.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    np.savez_compressed(out / "test_forecasts.npz", store_ids=data.store_ids, item_ids=data.item_ids,
                        origins=np.array([str(dates[s["test"]].date()) for s in tests]),
                        truth=np.stack([data.Y[:, s["test"]:s["test"] + H] for s in tests]).astype(np.float32),
                        **{m: np.stack([fc[m][s["test"]] for s in tests]).astype(np.float32)
                           for m in (*MODELS, *PROCEDURES)})
    log(f"[benchmark {key}] done in {(time.time() - t0) / 60:.1f} min -> {out}")
    return res


def verify(path: Path, benchmark: str, samples: list[tuple[str, str]], cache_root: Path = CACHE_ROOT,
           log=print) -> list[dict]:
    """Refit cached forecasts from scratch and compare: the reproducibility check."""
    data, info = load(Path(path), benchmark)
    cache = ForecastCache(Path(cache_root) / info["key"], data.dates)
    idx = {str(d.date()): i for i, d in enumerate(data.dates)}
    Xb = {}

    def baseline_X():
        if "X" not in Xb:
            di = list(range(MIN_HISTORY, data.n_days))
            Xb["X"] = (FeatureBuilder(data.store_ids, data.item_ids).build(data.Y, data.dates, di), di)
        return Xb["X"]
    out = []
    for origin, mid in samples:
        o = idx[origin]
        p = fit_predict(data, mid, o, baseline_X, log=lambda *_: None).astype(np.float32).astype(float)
        c = cache.get(o, mid)
        out.append({"origin": origin, "model": mid, "max_abs_difference": float(np.max(np.abs(p - c))),
                    "identical": bool(np.array_equal(p, c))})
        log(f"  verify {origin} {mid}: max |refit - cached| = {out[-1]['max_abs_difference']:.3g}")
    return out


VERIFY_SAMPLES = ("trend/lightgbm", "product/catboost", "seasonal/ets", "baseline/xgboost_recursive",
                  "moving_average/w28")


def recheck(path: Path, benchmark: str, report_root: Path = REPORT_ROOT, cache_root: Path = CACHE_ROOT,
            log=print) -> dict:
    """Reproducibility: refit a sample of cached forecasts from scratch, and recompute every selection and
    score from the cache; both must match. The outcome is stored in benchmark.json."""
    data, info = load(Path(path), benchmark)
    f = Path(report_root) / info["key"] / "benchmark.json"
    saved = json.loads(f.read_text(encoding="utf-8"))
    tests = plan(quarter_origins(data.dates))
    t_last = str(data.dates[tests[-1]["test"]].date())
    t_first = str(data.dates[tests[0]["test"]].date())
    samples = [(t_last if i % 2 == 0 else t_first, m) for i, m in enumerate(VERIFY_SAMPLES)]
    refit = verify(path, benchmark, samples, cache_root, log)
    cfg = PolicyConfig(saved["protocol"]["policy"]["margin_wape_points"],
                       saved["protocol"]["policy"]["require_every_window"])
    cache = ForecastCache(Path(cache_root) / info["key"], data.dates)
    records, fc = select_and_forecast(data, tests, cache, cfg)
    again = _clean({"tests": records, "evaluation": evaluate(data, tests, fc)})
    same = json.dumps(again["tests"], sort_keys=True) == json.dumps(saved["tests"], sort_keys=True) and         json.dumps(again["evaluation"], sort_keys=True) == json.dumps(saved["evaluation"], sort_keys=True)
    saved["reproducibility"]["verification"] = refit
    saved["reproducibility"]["selection_and_scores_recomputed_identical"] = same
    f.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    log(f"  selections and scores recomputed from the cache: {'identical' if same else 'DIFFERENT'}")
    return {"refit": refit, "recomputed_identical": same}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Independent nested rolling-origin benchmark")
    ap.add_argument("--data", help="a CSV (date, store, item, sales) or a generated dataset folder")
    ap.add_argument("--benchmark", choices=["public", "synthetic", "business"])
    ap.add_argument("--margin", type=float, default=PolicyConfig().margin_wape_points)
    ap.add_argument("--any-window", action="store_true", help="do not require improvement in every window")
    ap.add_argument("--forecasts-only", action="store_true")
    ap.add_argument("--verify", action="store_true", help="refit sampled forecasts and recompute every score")
    ap.add_argument("--report", action="store_true", help="(re)write the combined report from saved results")
    a = ap.parse_args(argv)
    if a.data and a.verify:
        recheck(Path(a.data), a.benchmark)
    elif a.data:
        run(Path(a.data), a.benchmark, PolicyConfig(a.margin, not a.any_window), forecasts_only=a.forecasts_only)
    if a.report or (a.data and not a.forecasts_only):
        from .benchmark_report import write_combined
        print(write_combined(REPORT_ROOT))


if __name__ == "__main__":
    main()
