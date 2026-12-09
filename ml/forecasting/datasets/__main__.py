"""Generate a synthetic dataset from the command line.

    python -m forecasting.datasets retail --seed 42 --out data/synthetic/retail-s42
    python -m forecasting.datasets urban --seed 7 --out data/synthetic/urban-s7 --years 3
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from . import generate_to


def main(argv=None) -> None:
    ap = argparse.ArgumentParser(description="Generate a reproducible synthetic dataset")
    ap.add_argument("kind", choices=["retail", "urban"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int)
    ap.add_argument("--years", type=int)
    ap.add_argument("--start-date")
    ap.add_argument("--stores", type=int, help="retail: stores; urban: warehouses")
    ap.add_argument("--items", type=int, help="retail: products; urban: materials")
    a = ap.parse_args(argv)
    kind = f"synthetic_{a.kind}"
    o = {k: v for k, v in {"seed": a.seed, "years": a.years, "start_date": a.start_date}.items() if v is not None}
    if a.stores is not None:
        o["n_stores" if a.kind == "retail" else "n_warehouses"] = a.stores
    if a.items is not None:
        o["n_items" if a.kind == "retail" else "n_materials"] = a.items
    meta = generate_to(kind, Path(a.out), **o)
    print(json.dumps({"name": meta["name"], "summary": meta["summary"], "events": {
        k: v for k, v in meta["events"].items() if not isinstance(v, list)}}, indent=2))


if __name__ == "__main__":
    main()
