"""The series container every engine trains and predicts on."""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from ..panel import CleaningReport, build_panel


@dataclass
class SeriesData:
    """Dense daily panel plus optional covariates.

    Y[s, t]       units on dates[t] for series s = (store_ids[s], item_ids[s])
    known[s, t]   a covariate known in advance (promotion depth, planned work), or None
    category[s]   integer product category of the series' item, or None
    """

    Y: np.ndarray
    dates: pd.DatetimeIndex
    store_ids: np.ndarray
    item_ids: np.ndarray
    known: np.ndarray | None = None
    category: np.ndarray | None = None
    report: CleaningReport = field(default_factory=CleaningReport)

    @property
    def n_series(self) -> int:
        return self.Y.shape[0]

    @property
    def n_days(self) -> int:
        return self.Y.shape[1]

    def known_until(self, end: int) -> np.ndarray | None:
        """Known covariate for days < end (what a model may see when forecasting from `end`)."""
        return None if self.known is None else self.known[:, :end]


def from_frame(df: pd.DataFrame, meta: dict | None = None) -> SeriesData:
    """Long table (date, store, item, sales[, known_event]) -> SeriesData.

    The item category comes from the dataset metadata (``entities.items[].category_id``)
    when the dataset provides one; the public benchmark has no categories.
    """
    panel = build_panel(df[["date", "store", "item", "sales"]])
    known = None
    if "known_event" in df.columns and (pd.to_numeric(df["known_event"], errors="coerce").fillna(0) != 0).any():
        k = df[["date", "store", "item", "known_event"]].copy()
        k["date"] = pd.to_datetime(k["date"]).dt.normalize()
        k["known_event"] = pd.to_numeric(k["known_event"], errors="coerce").fillna(0.0)
        wide = k.pivot_table(index=["store", "item"], columns="date", values="known_event", aggfunc="max")
        idx = pd.MultiIndex.from_arrays([panel.store_ids, panel.item_ids])
        known = wide.reindex(index=idx, columns=panel.dates).fillna(0.0).to_numpy(dtype=np.float64)
    category = None
    items = ((meta or {}).get("entities") or {}).get("items") or []
    cat_map = {int(it["item"]): int(it["category_id"]) for it in items if it.get("category_id") is not None}
    if cat_map:
        category = np.array([cat_map.get(int(i), 0) for i in panel.item_ids], dtype=np.int64)
    return SeriesData(panel.Y, panel.dates, panel.store_ids, panel.item_ids, known, category, panel.report)
