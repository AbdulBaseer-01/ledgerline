"""Reproducible synthetic dataset generators.

Every generated dataset is labelled synthetic in its ``dataset.json`` and in the
application. Retail and urban datasets are written to separate folders and are
never mixed with each other or with the public benchmark.

Both generators write the same long format the forecasting engines read
(``date, store, item, sales`` plus an optional ``known_event`` column holding a
covariate that is known in advance: promotion depth for retail, planned work for
urban inventory), so every engine can be benchmarked on them unchanged.
"""

import dataclasses
import time
from pathlib import Path

from .common import DATASET_FILE, SALES_FILE, load_dataset, write_dataset
from .synthetic_retail import RetailConfig, generate_retail
from .synthetic_urban import UrbanConfig, generate_urban

GENERATORS = {"synthetic_retail": (RetailConfig, generate_retail),
              "synthetic_urban": (UrbanConfig, generate_urban)}



def generate_to(kind: str, out_dir: Path, **overrides) -> dict:
    """Generate a dataset of the given kind with config overrides and write it to out_dir."""
    cfg_cls, gen = GENERATORS[kind]
    fields = {f.name for f in dataclasses.fields(cfg_cls)}
    unknown = set(overrides) - fields
    if unknown:
        raise ValueError(f"unknown {kind} settings: {sorted(unknown)}")
    cfg = cfg_cls(**overrides)
    t0 = time.time()
    df, meta, extra = gen(cfg)
    meta["generation_seconds"] = round(time.time() - t0, 2)
    return write_dataset(df, meta, Path(out_dir), extra)


__all__ = ["generate_to", "DATASET_FILE", "GENERATORS", "RetailConfig", "SALES_FILE", "UrbanConfig",
           "generate_retail", "generate_urban", "load_dataset", "write_dataset"]
