"""Reproducible training pipeline.

Usage (from the repository root):

    backend/.venv/Scripts/python -m forecasting.train --data data/raw/train.csv

Steps:
  1. Clean the long sales table and build a dense (series x day) panel.
  2. Build the leakage-free feature matrix once (features for day t use days < t).
  3. Rolling-origin backtest: for each fold, every candidate model sees only the
     days before the fold origin and forecasts the next 90 days recursively.
  4. Pick the candidate with the lowest pooled WAPE across folds.
  5. Fit empirical prediction intervals from the selected model's holdout errors.
  6. Refit the selected model on all data and save the artifact + metadata.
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

import joblib
import numpy as np
import pandas as pd
import sklearn
import xgboost

from . import metrics as M
from .features import FEATURE_DESCRIPTIONS, FEATURE_NAMES, MIN_HISTORY, FeatureBuilder
from .models import CANDIDATES, XGBRecursive
from .panel import build_panel, load_csv, profile_dataset

HORIZON = 90
EARLY_STOP_DAYS = 56
from .inference import ARTIFACT_FILE  # noqa: E402

DEFAULT_DATASET_INFO = {
    "name": "Store Item Demand Forecasting Challenge (train.csv)",
    "source": "Kaggle competition 'demand-forecasting-kernels-only' "
              "(https://www.kaggle.com/competitions/demand-forecasting-kernels-only)",
    "retrieved_from": "Public mirror of the competition train.csv on Hugging Face "
                      "(datasets/ibnummuhammad/coal-price-data, demand-forecasting-kernels-only/train.csv)",
}


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def new_version() -> str:
    return "fc-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")


def run_training(df: pd.DataFrame, out_root: Path, dataset_info: dict | None = None,
                 version: str | None = None, n_folds: int = 2, horizon: int = HORIZON,
                 xgb_params: dict | None = None, log=print) -> dict:
    t_start = time.time()
    version = version or new_version()
    dataset_info = {**DEFAULT_DATASET_INFO, **(dataset_info or {})}
    out_dir = Path(out_root) / version
    out_dir.mkdir(parents=True, exist_ok=True)

    log(f"[{version}] profiling and cleaning {len(df):,} rows")
    profile = profile_dataset(df)
    panel = build_panel(df)
    profile["cleaning"] = panel.report.as_dict()  # the full report, including the panel reindexing step
    Y, dates = panel.Y, panel.dates
    T = panel.n_days
    min_days = MIN_HISTORY + EARLY_STOP_DAYS + n_folds * horizon + 30
    if T < min_days:
        raise ValueError(f"need at least {min_days} days of history to train, got {T}")
    log(f"  panel: {panel.n_series} series x {T} days ({dates[0].date()} .. {dates[-1].date()})")

    fb = FeatureBuilder(panel.store_ids, panel.item_ids)
    day_index = list(range(MIN_HISTORY, T))
    t0 = time.time()
    X = fb.build(Y, dates, day_index)
    log(f"  feature matrix {X.shape[0]:,} x {X.shape[1]} built in {time.time() - t0:.0f}s")

    origins = [T - horizon * (n_folds - i) for i in range(n_folds)]
    fold_results: dict[str, list] = {name: [] for name in CANDIDATES}
    fold_meta, best_iters = [], []
    for fi, o in enumerate(origins):
        truth = Y[:, o:o + horizon]
        fold_meta.append({"fold": fi + 1, "train_end": str(dates[o - 1].date()),
                          "test_start": str(dates[o].date()),
                          "test_end": str(dates[o + horizon - 1].date())})
        log(f"  fold {fi + 1}: train <= {dates[o - 1].date()}, test {dates[o].date()} .. {dates[o + horizon - 1].date()}")
        for name, cls in CANDIDATES.items():
            t1 = time.time()
            if cls is XGBRecursive:
                model = XGBRecursive(**(xgb_params or {}))
                model.fit(Y, dates, panel.store_ids, panel.item_ids, X=X, day_index=day_index,
                          train_days=np.arange(MIN_HISTORY, o - EARLY_STOP_DAYS),
                          eval_days=np.arange(o - EARLY_STOP_DAYS, o), log=log)
                best_iters.append(model.best_iteration)
            else:
                model = cls().fit(Y[:, :o], dates[:o], panel.store_ids, panel.item_ids)
            pred = model.predict(Y[:, :o], dates[:o], horizon)
            fold_results[name].append((truth, pred))
            m = M.all_metrics(truth, pred)
            log(f"    {name:<20} WAPE {m['wape']:6.2f}%  sMAPE {m['smape']:6.2f}%  "
                f"MAE {m['mae']:6.2f}  RMSE {m['rmse']:6.2f}  ({time.time() - t1:.0f}s)")

    comparison = {}
    for name, folds in fold_results.items():
        yt = np.concatenate([t for t, _ in folds], axis=1)
        yp = np.concatenate([p for _, p in folds], axis=1)
        comparison[name] = {
            "algorithm": CANDIDATES[name].algorithm,
            "overall": M.all_metrics(yt, yp),
            "folds": [M.all_metrics(t, p) for t, p in folds],
            "by_horizon": M.bucket_metrics(folds[-1][0], folds[-1][1]),
        }
    selected = min(comparison, key=lambda k: comparison[k]["overall"]["wape"])
    log(f"  selected model: {selected} (pooled WAPE {comparison[selected]['overall']['wape']:.2f}%)")

    intervals = M.fit_intervals(fold_results[selected])
    coverage = M.interval_coverage(fold_results[selected], intervals)
    if len(fold_results[selected]) > 1:
        # honest check: intervals fitted on earlier folds, coverage measured on the last fold
        early = M.fit_intervals(fold_results[selected][:-1])
        oos = M.interval_coverage(fold_results[selected][-1:], early)
        coverage.update({"oos_coverage80": oos["coverage80"], "oos_coverage95": oos["coverage95"]})

    log("  refitting selected model on all data")
    t1 = time.time()
    if CANDIDATES[selected] is XGBRecursive:
        n_est = int(round(np.mean(best_iters) * 1.05))
        final = XGBRecursive(**{**(xgb_params or {}), "n_estimators": n_est})
        final.fit(Y, dates, panel.store_ids, panel.item_ids, X=X, day_index=day_index, log=log)
        importance = final.feature_importance()
    else:
        final = CANDIDATES[selected]().fit(Y, dates, panel.store_ids, panel.item_ids)
        importance = {}
    refit_seconds = time.time() - t1

    joblib.dump({"forecaster": final, "store_ids": panel.store_ids, "item_ids": panel.item_ids,
                 "intervals": intervals, "version": version}, out_dir / ARTIFACT_FILE, compress=3)

    # Out-of-sample holdout predictions of the selected model (each fold's model never saw its test days).
    np.savez_compressed(
        out_dir / "holdout.npz", store_ids=panel.store_ids, item_ids=panel.item_ids,
        fold_starts=np.array([str(dates[o].date()) for o in origins]),
        truth=np.stack([t for t, _ in fold_results[selected]]),
        pred=np.stack([p for _, p in fold_results[selected]]))

    trained_at = datetime.now(timezone.utc).isoformat()
    sel = comparison[selected]
    metadata = {
        "version": version,
        "model_name": f"Demand forecaster {version}",
        "selected_candidate": selected,
        "algorithm": CANDIDATES[selected].algorithm,
        "params": getattr(final, "params", {}),
        "trained_at": trained_at,
        "duration_seconds": round(time.time() - t_start, 1),
        "refit_seconds": round(refit_seconds, 1),
        "horizon_days": horizon,
        "validation": {
            "scheme": f"Rolling-origin backtest, {n_folds} folds x {horizon} days, recursive multi-step forecasts. "
                      f"Each fold trains only on days before its origin; XGBoost early-stops on the "
                      f"{EARLY_STOP_DAYS} days before the origin.",
            "folds": fold_meta,
            "start": fold_meta[0]["test_start"], "end": fold_meta[-1]["test_end"],
        },
        "metrics": sel["overall"],
        "metrics_by_horizon": sel["by_horizon"],
        "comparison": comparison,
        "intervals": intervals,
        "interval_coverage": coverage,
        "feature_importance": importance,
        "training": {
            "records": int(len(df)),
            "series": int(panel.n_series),
            "stores": int(len(np.unique(panel.store_ids))),
            "items": int(len(np.unique(panel.item_ids))),
            "train_start": str(dates[0].date()), "train_end": str(dates[-1].date()),
            "feature_rows": int(X.shape[0]),
            "min_history_days": MIN_HISTORY,
        },
        "dataset": {**dataset_info, "profile": profile},
        "environment": {"python": sys.version.split()[0], "platform": platform.platform(),
                        "numpy": np.__version__, "pandas": pd.__version__,
                        "scikit_learn": sklearn.__version__, "xgboost": xgboost.__version__},
    }
    features = {"names": FEATURE_NAMES, "descriptions": FEATURE_DESCRIPTIONS,
                "min_history_days": MIN_HISTORY,
                "leakage_guard": "Features for day t are computed from sales on days < t only."}
    preprocessing = {
        "steps": [
            "Parse dates, coerce sales to numeric; drop rows with missing date/store/item/sales",
            "Clip negative sales to 0",
            "Sum duplicate (date, store, item) rows",
            "Flag (not remove) outliers above Q3 + 3*IQR per series",
            "Reindex every series onto a continuous daily calendar; missing days become 0 sales",
        ],
        "cleaning_report": panel.report.as_dict(),
    }
    for fname, payload in (("metadata.json", metadata), ("features.json", features),
                           ("preprocessing.json", preprocessing)):
        (out_dir / fname).write_text(json.dumps(payload, indent=2, default=str))
    write_report(metadata, out_dir / "evaluation_report.md")
    log(f"[{version}] done in {metadata['duration_seconds']:.0f}s -> {out_dir}")
    return metadata


def write_report(meta: dict, path: Path) -> None:
    lines = [f"# Model evaluation report — {meta['version']}", "",
             f"Trained {meta['trained_at']} in {meta['duration_seconds']:.0f}s.", "",
             "## Dataset", "",
             f"- {meta['dataset']['name']}", f"- Source: {meta['dataset']['source']}",
             f"- Retrieved from: {meta['dataset'].get('retrieved_from', '-')}",
             f"- {meta['training']['records']:,} records, {meta['training']['stores']} stores, "
             f"{meta['training']['items']} items, {meta['training']['train_start']} .. {meta['training']['train_end']}",
             "", "## Validation", "", meta["validation"]["scheme"], ""]
    for f in meta["validation"]["folds"]:
        lines.append(f"- Fold {f['fold']}: train ≤ {f['train_end']}, test {f['test_start']} .. {f['test_end']}")
    lines += ["", "## Candidate comparison (pooled over folds, daily store-item level)", "",
              "| Model | WAPE % | sMAPE % | MAE | RMSE | Bias % |", "|---|---:|---:|---:|---:|---:|"]
    for name, c in sorted(meta["comparison"].items(), key=lambda kv: kv[1]["overall"]["wape"]):
        o = c["overall"]
        mark = " **(selected)**" if name == meta["selected_candidate"] else ""
        lines.append(f"| {c['algorithm']}{mark} | {o['wape']:.2f} | {o['smape']:.2f} | {o['mae']:.2f} | "
                     f"{o['rmse']:.2f} | {o['bias']:+.2f} |")
    lines += ["", "## Selected model by horizon (last fold)", "",
              "| Days ahead | WAPE % | sMAPE % | MAE | RMSE |", "|---|---:|---:|---:|---:|"]
    for b, m in meta["metrics_by_horizon"].items():
        lines.append(f"| {b[1:]} | {m['wape']:.2f} | {m['smape']:.2f} | {m['mae']:.2f} | {m['rmse']:.2f} |")
    cov = meta["interval_coverage"]
    lines += ["", "## Prediction intervals", "", meta["intervals"]["method"] + ".",
              f"Holdout coverage (in-sample for the interval fit): 80% band {cov['coverage80']:.1f}%, "
              f"95% band {cov['coverage95']:.1f}%."]
    if "oos_coverage80" in cov:
        lines.append(f"Out-of-sample check (intervals fitted on earlier folds, scored on the last fold): "
                     f"80% band {cov['oos_coverage80']:.1f}%, 95% band {cov['oos_coverage95']:.1f}%.")
    lines.append("")
    if meta["feature_importance"]:
        lines += ["## Top features (gain share)", ""]
        for k, v in list(meta["feature_importance"].items())[:12]:
            lines.append(f"- `{k}`: {100 * v:.1f}%")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Train the demand forecasting model")
    ap.add_argument("--data", default="data/raw/train.csv")
    ap.add_argument("--out", default="ml/artifacts")
    ap.add_argument("--folds", type=int, default=2)
    ap.add_argument("--horizon", type=int, default=HORIZON)
    ap.add_argument("--version")
    a = ap.parse_args(argv)
    path = Path(a.data)
    df = load_csv(path)
    info = {"file": str(path), "sha256": file_sha256(path)}
    meta = run_training(df, Path(a.out), info, version=a.version, n_folds=a.folds, horizon=a.horizon)
    print(json.dumps({"version": meta["version"], "selected": meta["selected_candidate"],
                      "metrics": meta["metrics"]}, indent=2))


if __name__ == "__main__":
    main()
