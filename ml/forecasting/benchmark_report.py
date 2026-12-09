"""Markdown report for the independent benchmark, built only from saved benchmark.json files.

    python -m forecasting.benchmark --report
"""

from __future__ import annotations

import json
from pathlib import Path

LABELS = {"naive": "Naive", "seasonal_naive": "Seasonal naive", "moving_average": "Moving average",
          "baseline": "Original XGBoost", "seasonal": "Seasonal engine", "trend": "Trend engine",
          "product": "Product engine", "super": "Super Model",
          "policy": "Policy choice (margin rule)", "lowest_validation": "Lowest-validation choice"}
MODELS = ("naive", "seasonal_naive", "moving_average", "baseline", "seasonal", "trend", "product", "super")
PROCEDURES = ("policy", "lowest_validation")
REPORT_FILE = "BENCHMARK_REPORT.md"


def _f(x, d=2, sign=False):
    if x is None:
        return "n/a"
    return f"{x:+.{d}f}" if sign else f"{x:.{d}f}"


def _table(head: list[str], rows: list[list[str]], align: str | None = None) -> list[str]:
    align = align or "l" + "r" * (len(head) - 1)
    sep = ["---" if a == "l" else "---:" for a in align]
    return ["| " + " | ".join(head) + " |", "| " + " | ".join(sep) + " |"] + ["| " + " | ".join(r) + " |"
                                                                            for r in rows]


def load_results(root: Path) -> list[dict]:
    out = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(Path(root).glob("*/benchmark.json"))]
    return sorted(out, key=lambda r: (r["dataset"]["synthetic"], r["dataset"]["key"]))


ORIGINAL_DESIGN_HOLDOUT_START = "2017-07-05"


def _subset_wape(by_window: dict, keep: list[str]) -> float:
    """Pooled WAPE over some windows from per-window WAPE and MAE (every window has the same number of cells)."""
    err = sum(by_window[o]["mae"] for o in keep)
    act = sum(by_window[o]["mae"] * 100 / by_window[o]["wape"] for o in keep)
    return 100 * err / act


def protocol_section(results: list[dict]) -> list[str]:
    pol = results[0]["protocol"]["policy"]
    L = ["## 1. Evaluation protocol", "",
         "Nested rolling-origin evaluation with an expanding training window. It is separate from the six-window "
         "suite used to train the deployed models: different origins (calendar-quarter starts), every candidate "
         "refitted at every origin, and every selection made again inside the benchmark. No result of the "
         "six-window suite is read.", "",
         "- **Origins**: 1 Jan, 1 Apr, 1 Jul and 1 Oct, from the first with 365 days of history plus 270 days of "
         "training anchors, to the last whose 90-day window fits in the data.",
         "- **Training**: at origin *o*, each model is fitted on every day before *o* and forecasts days *o* .. "
         "*o*+89. A model never sees a day it is scored on.",
         "- **Validation windows** of a test origin *t*: the two most recent origins whose 90-day windows end "
         "before *t*.",
         "- **Meta-training windows** of a validation origin *v*: origins whose windows end before *v*. The Super "
         "Model used at *t* is refitted on all windows that end before *t*.",
         "- **Test window**: *t* .. *t*+89, scored once after every choice for *t* is fixed. The code reads the "
         "actuals of a test window only in the evaluation step, after selection; a unit test corrupts the "
         "last test window's actuals and checks that no choice changes.",
         "- Every model, including the simple baselines, is scored on the same test windows, series and days, "
         "at horizons 1..90.", "",
         "### Selection levels", ""]
    L += _table(["Level", "What is chosen", "Data used", "Never uses"], [
        ["0 (inside a fit)", "Boosting rounds (early stopping); ridge / ElasticNet penalties",
         "Last 56 days before the origin; meta-training rows", "Any day at or after the origin"],
        ["1A hyperparameters", "Seasonal-naive season length; moving-average window",
         "Pooled WAPE on the 2 validation windows", "Test window"],
        ["1B engine algorithm", "One of 3 candidates per engine", "Pooled WAPE on the 2 validation windows",
         "Test window"],
        ["1C meta-learner", "Ridge, ElasticNet or weighted average",
         "Each fitted on windows before a validation window, scored on it", "Test window"],
        ["1D production", f"Promotion policy: {pol['rule']} (margin {pol['margin_wape_points']:.2f}); "
         "incumbent at the first window: the original XGBoost", "Validation WAPE, pooled and per window",
         "Test window"],
        ["2 final evaluation", "Nothing", "Test window", "n/a"],
    ], "llll")
    L += ["", "Two selection procedures are scored as if they were models: **Policy choice** deploys what the "
          "margin rule keeps or promotes at each window; **Lowest-validation choice** deploys the model with the "
          "lowest validation WAPE (the rule the six-window suite uses). Their test scores estimate what each rule "
          "delivers, including the cost of choosing.", ""]
    return L


def windows_table(r: dict) -> list[str]:
    rows = []
    for t in r["tests"]:
        rows.append([t["test_origin"], t["season"], t["train_cutoff"], f"{t['test_period'][0]} .. {t['test_period'][1]}",
                     "; ".join(f"{a} .. {b}" for a, b in t["validation_windows"]),
                     ", ".join(t["final_meta_training_windows"][:1]) + f" .. {t['final_meta_training_windows'][-1]} "
                     f"({len(t['final_meta_training_windows'])})"])
    return _table(["Test origin", "Season", "Training cutoff (last day)", "Test period", "Validation windows",
                   "Super Model meta-training origins"], rows, "llllll")


def provenance(r: dict) -> list[str]:
    d, p = r["dataset"], r["data"]
    L = [f"- **{d.get('name')}** (`{d['key']}`), benchmark: {d['benchmark']}"]
    if d.get("synthetic"):
        L.append(f"  - **{d.get('label')}**. Kind: {d.get('kind')}, seed {d.get('seed')}. {d.get('source')}.")
    else:
        L.append(f"  - Source: {d.get('source')}. Retrieved from: {d.get('retrieved_from')}.")
    L.append(f"  - File `{d['file']}`, sha256 `{d['sha256']}`")
    L.append(f"  - {p['series']} series, {p['start']} .. {p['end']} ({p['days']} days)"
             + ("; has a known-in-advance event covariate" if p["has_known_covariate"] else ""))
    return L


def results_section(r: dict, n: str) -> list[str]:
    ev, sel = r["evaluation"], r["selection"]
    d = r["dataset"]
    synth = d.get("synthetic")
    title = f"{d.get('name')} (`{d['key']}`)"
    L = [f"### {n} {title}", ""]
    if synth:
        L += [f"> **{d.get('label')}** These results describe the simulator, not any real organisation.", ""]
    L += windows_table(r) + [""]
    models = [m for m in (*MODELS, *PROCEDURES) if m in ev["pooled"]]

    pooled = ev["pooled"]
    best = min(MODELS, key=lambda m: pooled[m]["wape"])
    L += [f"**Pooled over {len(r['tests'])} test windows** ({ev['zero_demand']['series']} series x "
          f"{len(r['tests'])} x 90 days). Bias is total forecast minus total actual, as % of actual.", ""]
    L += _table(["Model", "WAPE %", "MAE", "RMSE", "Bias %", "sMAPE %"],
                [[("**" + LABELS[m] + "**") if m == best else LABELS[m], _f(pooled[m]["wape"]),
                  _f(pooled[m]["mae"]), _f(pooled[m]["rmse"]), _f(pooled[m]["bias"], sign=True),
                  _f(pooled[m]["smape"])] for m in models])
    L += ["", f"Lowest pooled test WAPE among the eight models: **{LABELS[best]}** ({_f(pooled[best]['wape'])}%). "
          "This is a measurement on these windows, not a general ranking.", ""]
    if not synth:
        # the original model's settings were chosen on 2017-07-05 .. 2017-12-31; drop windows that touch it
        keep = [t["test_origin"] for t in r["tests"] if t["test_period"][1] < ORIGINAL_DESIGN_HOLDOUT_START]
        if 0 < len(keep) < len(r["tests"]):
            sub = {m: _subset_wape(ev["by_window"][m], keep) for m in MODELS}
            order = sorted(MODELS, key=lambda m: sub[m])
            L += [f"Sensitivity: over the {len(keep)} windows that end before {ORIGINAL_DESIGN_HOLDOUT_START} (the start "
                  "of the holdout the original XGBoost was designed on), pooled test WAPE is "
                  + ", ".join(f"{LABELS[m]} {_f(sub[m])}%" for m in order[:4]) + ".", ""]

    L += ["**Test WAPE % by window**", ""]
    head = ["Test origin", "Season", *[LABELS[m] for m in models]]
    rows = []
    for t in r["tests"]:
        o = t["test_origin"]
        vals = {m: ev["by_window"][m][o]["wape"] for m in MODELS}
        low = min(vals, key=vals.get)
        rows.append([o, t["season"], *[("**" + _f(ev["by_window"][m][o]["wape"]) + "**") if m == low
                                       else _f(ev["by_window"][m][o]["wape"]) for m in models]])
    L += _table(head, rows, "ll" + "r" * len(models)) + ["", "Bold: lowest of the eight models in that window.", ""]

    L += ["**Test WAPE % by season** (pooled over the windows that start in that quarter)", ""]
    seasons = list(ev["by_season"][models[0]])
    seasons.sort()
    L += _table(["Model", *[f"{s} ({sum(t['season'] == s for t in r['tests'])})" for s in seasons]],
                [[LABELS[m], *[_f(ev["by_season"][m][s]["wape"]) for s in seasons]] for m in models])
    L += ["", "**Test WAPE % by forecast horizon** (days after the origin, pooled over windows)", ""]
    buckets = list(ev["by_horizon"][models[0]])
    L += _table(["Model", *[f"days {b[1:]}" for b in buckets]],
                [[LABELS[m], *[_f(ev["by_horizon"][m][b]["wape"]) for b in buckets]] for m in models])
    L += ["", "**Test bias % by forecast horizon**", ""]
    L += _table(["Model", *[f"days {b[1:]}" for b in buckets]],
                [[LABELS[m], *[_f(ev["by_horizon"][m][b]["bias"], sign=True) for b in buckets]] for m in MODELS])

    z = ev["zero_demand"]
    L += ["", "**Per-series test WAPE %** (each series pooled over all its test days)", "",
          f"Series with no demand in any test day have undefined WAPE and are excluded: "
          f"{z['series_with_undefined_wape']} of {z['series']}. Series-windows with no demand: "
          f"{z['series_windows_with_no_demand']} of {z['series_windows']}; zero-demand days: "
          f"{100 * z['zero_demand_day_share']:.1f}% of all test days. Zero-demand days stay in every pooled WAPE: a "
          "forecast above 0 on such a day adds to the error, while the actual adds nothing to the denominator.", ""]
    L += _table(["Model", "Median", "25th pct", "75th pct", "90th pct", "Best on series"],
                [[LABELS[m], _f(ev["per_series"][m]["median"]), _f(ev["per_series"][m]["p25"]),
                  _f(ev["per_series"][m]["p75"]), _f(ev["per_series"][m]["p90"]),
                  str(ev["per_series"][m]["best_on_series"]) if ev["per_series"][m]["best_on_series"] is not None
                  else "-"] for m in models])

    L += ["", "**Paired comparisons on the test windows** (A minus B; negative = A has lower error)", "",
          "The 95% range resamples 7-day blocks of all series across the test windows (2,000 draws). It reflects "
          "day-to-day noise inside these windows only, not refitting randomness, other periods or other data.", ""]
    rows = []
    for k, v in ev["paired"].items():
        a, b = k.split("-vs-")
        lo, hi = v["week_block_bootstrap_95"]
        rows.append([LABELS[a], LABELS[b], _f(v["pooled_wape_difference"], sign=True),
                     f"{v['windows_a_better']} of {v['windows']}",
                     f"{v['series_a_better']} of {v['series_compared']}", f"{_f(lo, sign=True)} .. {_f(hi, sign=True)}",
                     "yes" if (lo > 0 or hi < 0) else "no"])
    L += _table(["A", "B", "WAPE diff (points)", "Windows A lower", "Series A lower", "95% range",
                 "Range excludes 0"], rows, "llrrrrl")

    L += ["", "**Choices made on validation windows** (count over test windows)", ""]
    L.append("- Engine algorithms: " + "; ".join(f"{e}: " + ", ".join(f"{k} x{c}" for k, c in v.items())
                                                for e, v in sel["engine_algorithms"].items()))
    L.append("- Super Model meta-learner: " + ", ".join(f"{k} x{c}" for k, c in sel["meta_learner"].items()))
    L.append("- Simple baselines: " + "; ".join(f"{f}: " + ", ".join(f"{k} x{c}" for k, c in v.items())
                                               for f, v in sel["hyperparameters"].items()))
    L.append("- Lowest-validation rule picked: " + ", ".join(f"{LABELS[k]} x{c}" for k, c in sel["lowest_validation"].items()))
    L.append("- Margin policy kept or promoted: " + ", ".join(f"{LABELS[k]} x{c}" for k, c in sel["policy"].items())
             + " (" + ", ".join(f"{k} x{c}" for k, c in sel["policy_outcomes"].items()) + ")")
    L += ["", "**Production decisions per window** (validation only)", ""]
    rows = []
    for t, h in zip(r["tests"], sel["hindsight"]):
        dcs = t["policy_decision"]
        rows.append([t["test_origin"], LABELS[dcs["incumbent"]], LABELS[dcs["challenger"]], dcs["outcome"],
                     LABELS[dcs["selected"]], LABELS[h["best_on_this_test_window"]],
                     _f(h["policy_regret_points"]), dcs["reason"].replace("|", "/")])
    L += _table(["Test origin", "Incumbent", "Best on validation", "Outcome", "Deployed", "Best on test (hindsight)",
                 "Regret (points)", "Reason recorded"], rows, "llllllrl")
    L += ["", "**Validation vs test**: mean of (test WAPE - validation WAPE) per model over the test windows. "
          "Positive means the validation score was optimistic. The engines and the Super Model are each the best of "
          "several options on their validation windows, the original XGBoost is not; differences in difficulty "
          "between periods also enter this number, so it is not a pure measure of selection bias.", ""]
    L += _table(["Model", "Test - validation (points)"],
                [[LABELS[m], _f(v, sign=True)] for m, v in sel["test_minus_validation_wape"].items()])
    L.append("")
    return L


def config_section(r: dict) -> list[str]:
    c = r["configurations"]
    L = ["## 4. Model configurations", "",
         "Engine and original-model hyperparameters are fixed in code; only boosting rounds are tuned per fit "
         "(level 0). Nothing below was tuned on any benchmark window.", ""]
    rows = [[LABELS[f], v["description"], ", ".join(f"{k}={x}" for k, x in v["variants"].items() if x is not None)
             or "none"] for f, v in c["simple_baselines"].items()]
    o = c["original_model"]
    rows.append(["Original XGBoost", o["algorithm"] + "; " + o["rounds"],
                 ", ".join(f"{k}={v}" for k, v in o["params"].items() if k not in ("n_jobs",))])
    for e, cands in c["engines"].items():
        for k, v in cands.items():
            params = v.get("params")
            ps = ", ".join(f"{a}={b}" for a, b in params.items() if a not in ("n_jobs", "thread_count", "verbose",
                                                                                "allow_writing_files")) if params \
                else ", ".join(f"{a}={b}" for a, b in v.items() if a not in ("algorithm",))
            extra = f"; {len(v['features'])} features, anchors every {v['anchor_stride_days']} days" \
                if v.get("features") else ""
            rows.append([f"{LABELS[e]}: {k}", v["algorithm"] + extra, ps])
    for k, v in c["meta_learners"].items():
        rows.append([f"Super Model: {k}", v["algorithm"], v["description"]])
    L += _table(["Model", "Algorithm", "Settings"], rows, "lll")
    L += ["", f"Known covariate: {c['known_covariate']}", ""]
    return L


LIMITATIONS = [
    "**Selection flattering the engines.** Each engine and the Super Model are the best of three options on the "
    "validation windows; the original XGBoost and the simple baselines have fewer or no options. The validation "
    "optimism table measures this. Test windows are unaffected: they are scored after the choice.",
    "**The original XGBoost was designed earlier, partly on this data.** Its settings and its preference over a "
    "seasonal profile were chosen by its own training script on the last 180 days of the public data "
    "(2017-07-05 .. 2017-12-31), which overlap the last two public test windows here. Its results in those two "
    "windows may be slightly optimistic; the earlier eight windows are not affected.",
    "**Engine feature sets and candidate lists were designed after looking at the public data.** No benchmark "
    "window was used to tune them, but their design is not independent of the dataset.",
    "**Meta-learner validation scores** use engine algorithms chosen on the same validation windows, which "
    "flatters all three meta-learners equally; the Super Model's test score is not affected.",
    "**Overlapping training data.** Successive test windows share most of their training history, so the "
    "per-window results are not independent experiments. Window counts (\"A lower in k of n windows\") "
    "describe consistency, not significance.",
    "**What the intervals cover.** The 7-day-block bootstrap describes noise within the test days. It does not "
    "cover model-refitting randomness, other years, other products or other organisations. No p-values are "
    "reported.",
    "**The public dataset is regular and probably synthetic itself** (a Kaggle competition set with smooth "
    "weekly and annual seasonality, no stock-outs, no promotions, no missing days). Conclusions may not transfer "
    "to real municipal or retail demand.",
    "**Synthetic results test the simulator.** The retail and urban datasets are generated with a known event "
    "covariate that models are told about in advance. They show how the models behave on that simulator, not "
    "real-world accuracy, and they cover only two test windows (Q3 and Q4 2024) because the series are three "
    "years long.",
    "**Horizon.** All models forecast 90 days from each origin; shorter horizons are scored as days 1..k of the "
    "same forecasts, not with models refitted for short horizons.",
]


def write_combined(root: Path) -> Path:
    root = Path(root)
    results = load_results(root)
    if not results:
        raise FileNotFoundError(f"no benchmark.json under {root}")
    public = [r for r in results if not r["dataset"].get("synthetic")]
    synth = [r for r in results if r["dataset"].get("synthetic")]
    L = ["# Independent forecasting benchmark", "",
         "Reproducible benchmark of the platform's forecasting models under a nested rolling-origin protocol. "
         "Generated by `python -m forecasting.benchmark` from saved results; every number below is measured. "
         "Public-dataset results (section 5) and synthetic results (section 6) are reported separately. "
         "Synthetic results are not real-world validation.", ""]
    L += protocol_section(results)
    L += ["## 2. Dataset provenance", ""]
    for r in results:
        L += provenance(r)
    L += ["", "## 3. Models compared", "",
          "Naive, seasonal naive, moving average, the original XGBoost (recursive, the platform's first production "
          "model), the Seasonal, Trend and Product engines, and the Super Model (stacking ensemble of the three "
          "engines). All forecast daily units per location and product for days 1..90 after the origin.", ""]
    L += config_section(results[0])
    L += ["## 5. Public dataset results", ""]
    for i, r in enumerate(public, 1):
        L += results_section(r, f"5.{i}")
    L += ["## 6. Synthetic dataset results (SYNTHETIC, not real-world validation)", ""]
    for i, r in enumerate(synth, 1):
        L += results_section(r, f"6.{i}")
    L += ["## 7. Limitations and possible selection bias", ""] + [f"- {x}" for x in LIMITATIONS]
    L += ["", "## 8. Reproducing", "",
          "From `ml/`, with the backend's virtual environment:", "", "```"]
    L += [r["reproducibility"]["command"] for r in results]
    L += ["python -m forecasting.benchmark --report", "```", "",
          "Fitted forecasts are cached per origin and model under `ml/artifacts/benchmark/<dataset>/`; a rerun "
          "only fits what is missing, and selection and scoring are recomputed from the cache. "
          "`--verify` (with `--data` and `--benchmark`) refits a sample of cached forecasts from scratch, "
          "recomputes every selection and score from the cache, and records both checks below.", ""]
    for r in results:
        rp = r["reproducibility"]
        L.append(f"- `{r['dataset']['key']}`: code fingerprint `{rp['code_fingerprint']}`, created {r['created_at']}, "
                 + ", ".join(f"{k} {v}" for k, v in rp["environment"].items() if k != "platform"))
        if "selection_and_scores_recomputed_identical" in rp:
            L.append("  - Selections and scores recomputed from the cached forecasts: "
                     + ("identical to the saved results" if rp["selection_and_scores_recomputed_identical"]
                        else "**different from the saved results**"))
        if rp.get("verification"):
            L.append("  - Refit check: " + "; ".join(
                f"{v['origin']} {v['model']}: {'identical' if v['identical'] else 'max diff ' + _f(v['max_abs_difference'], 4)}"
                for v in rp["verification"]))
    path = root / REPORT_FILE
    path.write_text("\n".join(L) + "\n", encoding="utf-8")
    return path
