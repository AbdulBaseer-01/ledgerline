"""Register model artifacts trained offline with the running database.

Original model (``python -m forecasting.train``):

    python -m app.register_model                       # newest fc-* folder in ml/artifacts, activate it
    python -m app.register_model ../ml/artifacts/fc-20261207-083650 --no-activate

Four-engine suite (``python -m forecasting.engines.suite``):

    python -m app.register_model ../ml/artifacts/suite-20261207-103611
    python -m app.register_model --suite                # newest suite-* folder

A public or business suite puts its production choice (lowest validation WAPE) live and
regenerates forecasts; ``--no-activate`` only records it. Synthetic suites are always recorded
for comparison only. Restart the API afterwards so it reloads the cached models.
"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path

from .db import SessionLocal
from .services import datasets as ds_svc
from .services import forecasting as fc_svc
from .services import registry


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("artifact", nargs="?", type=Path, help="artifact or suite folder (default: newest)")
    ap.add_argument("--suite", action="store_true", help="with no folder given, register the newest suite")
    ap.add_argument("--no-activate", action="store_true", help="record only; leave production unchanged")
    a = ap.parse_args()
    art = a.artifact
    if art is None:
        suites = registry.suite_dirs()
        art = (suites[-1] if suites else None) if a.suite else registry.latest_artifact_dir()
    db = SessionLocal()
    try:
        if art is not None and (art / "suite.json").exists():
            ds_svc.ensure_builtin(db)
            res = registry.register_suite(db, art.resolve(), trigger="cli", apply_production=not a.no_activate)
            db.commit()
            for e, mv in res["versions"].items():
                print(f"registered {mv.version} ({mv.status.value}); test WAPE {mv.details['test_metrics']['wape']:.2f}%")
            print(res["message"] or f"production choice on validation: {res['production']} (not applied)")
            return
        if art is None or not (art / "metadata.json").exists():
            raise SystemExit(f"no model artifact found at {art}")
        mv = registry.register_artifact(db, art.resolve(), trigger="cli", make_active=not a.no_activate)
        if not a.no_activate:
            fc_svc.generate_run(db)
        db.commit()
        print(f"registered {mv.version} ({mv.status.value}); WAPE {mv.details['comparison'][mv.candidate]['overall']['wape']:.2f}%")
    finally:
        db.close()


if __name__ == "__main__":
    main()
