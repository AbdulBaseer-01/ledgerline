"""Synthetic multi-store retail demand.

Demand is generated from an explicit structural process, not independent noise:

    log mean demand[s, i, t] = log(popularity_i x store size_s)
                             + product lifecycle_i(t) + store trend_s(t)
                             + weekly pattern_category(dow)        (+ small store tweak)
                             + annual season_category(day of year)  (store-regional amplitude)
                             + holiday / pre-holiday effects_category
                             + promotion lift_i(t) and post-promotion dip
                             + persistent AR(1) deviation_{s,i}(t)
                             + shocks (store closures, viral item spikes)
    sales = NegativeBinomial(mean demand), then capped by stock during supply stock-outs.

Promotions are chain-wide and planned in advance, so their depth is exposed as
``known_event`` (0 = full price, 0.3 = 30% off). Supplier lead times are part of
the product metadata. Everything is driven by one seed.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .common import ar1_noise, holiday_calendar, neg_binomial

GENERATOR_VERSION = "retail-1.0"

# name, weekly multipliers Mon..Sun, annual amplitude, annual peak day, holiday sensitivity,
# price range, promotion price elasticity, supplier
CATEGORIES = [
    ("Fresh Produce", (0.92, 0.88, 0.92, 0.98, 1.08, 1.22, 1.00), 0.22, 195, 1.25, (1.0, 5.0), -1.6, 0),
    ("Dairy & Eggs", (0.96, 0.93, 0.95, 0.99, 1.05, 1.14, 0.98), 0.07, 350, 1.20, (1.5, 6.0), -1.3, 0),
    ("Beverages", (0.90, 0.86, 0.90, 0.97, 1.12, 1.27, 0.98), 0.32, 200, 1.35, (1.0, 8.0), -2.0, 1),
    ("Snacks", (0.88, 0.85, 0.90, 0.98, 1.15, 1.26, 0.98), 0.12, 355, 1.45, (1.5, 6.0), -2.2, 1),
    ("Bakery", (0.93, 0.90, 0.93, 0.97, 1.06, 1.21, 1.00), 0.06, 355, 1.30, (2.0, 7.0), -1.4, 2),
    ("Household", (1.00, 0.95, 0.96, 0.98, 1.03, 1.10, 0.98), 0.05, 90, 1.05, (3.0, 18.0), -1.8, 3),
    ("Personal Care", (0.98, 0.95, 0.97, 0.99, 1.04, 1.09, 0.98), 0.08, 170, 1.05, (2.5, 14.0), -1.7, 4),
    ("Frozen", (0.92, 0.88, 0.92, 0.98, 1.10, 1.22, 0.98), 0.28, 205, 1.15, (2.5, 10.0), -1.9, 5),
    ("Seasonal & Gifts", (0.85, 0.82, 0.88, 0.95, 1.12, 1.35, 1.03), 0.85, 352, 1.90, (5.0, 30.0), -1.5, 5),
]
SUPPLIERS = [  # name, mean lead time (days), std of lead time
    ("Valley Fresh Farms", 2, 0.7), ("Summit Beverage Co.", 6, 1.5), ("Hearth Bakery Supply", 3, 1.0),
    ("Northline Home Goods", 12, 3.0), ("Clearwater Personal Care", 9, 2.5), ("Polar & Seasonal Imports", 21, 6.0),
]
STORE_NAMES = ["Downtown", "Riverside", "Old Town", "Hillcrest", "Harbor Point", "Northside", "Eastgate",
               "Westfield", "Union Square", "Lakeside", "Brookfield", "Maple Grove", "Cedar Park", "Fairview",
               "Southgate", "Meadowbrook", "Pinecrest", "Bayview", "Elm Street", "Kingsway"]


@dataclass
class RetailConfig:
    seed: int = 42
    n_stores: int = 8
    n_items: int = 30
    start_date: str = "2022-01-01"
    years: int = 3
    mean_daily_units: float = 18.0        # median product at an average store
    promotions_per_item_year: float = 5.0
    store_shocks_per_year: float = 3.0
    viral_events_per_year: float = 4.0    # across the whole catalogue
    stockouts_per_series_year: float = 0.6
    dispersion: float = 12.0              # negative binomial k (lower = noisier)

    def validate(self) -> "RetailConfig":
        if not 2 <= self.n_stores <= 20:
            raise ValueError("n_stores must be between 2 and 20")
        if not 5 <= self.n_items <= 80:
            raise ValueError("n_items must be between 5 and 80")
        if not 2 <= self.years <= 5:
            raise ValueError("years must be between 2 and 5")
        if self.dispersion <= 0 or self.mean_daily_units <= 0:
            raise ValueError("dispersion and mean_daily_units must be positive")
        pd.Timestamp(self.start_date)
        return self


def generate_retail(cfg: RetailConfig) -> tuple[pd.DataFrame, dict, dict[str, pd.DataFrame]]:
    cfg.validate()
    rng = np.random.default_rng(cfg.seed)
    dates = pd.date_range(cfg.start_date, periods=int(round(365.25 * cfg.years)), freq="D")
    T, S, I = len(dates), cfg.n_stores, cfg.n_items
    dow = dates.day_of_week.to_numpy()
    doy = dates.day_of_year.to_numpy()
    years_elapsed = np.arange(T) / 365.25

    # ---- products ---------------------------------------------------------------------------
    cat_of = np.concatenate([np.arange(len(CATEGORIES)), rng.integers(0, len(CATEGORIES), I)])[:I]
    rng.shuffle(cat_of)
    popularity = cfg.mean_daily_units * rng.lognormal(0, 0.6, I)
    kinds = rng.choice(["stable", "growing", "declining", "launch"], I, p=[0.55, 0.2, 0.15, 0.1])
    life = np.zeros((I, T))
    launch_day = np.full(I, -1)
    for i, k in enumerate(kinds):
        if k == "stable":
            life[i] = rng.normal(0.02, 0.03) * years_elapsed
        elif k == "growing":
            life[i] = rng.uniform(0.18, 0.45) * years_elapsed
        elif k == "declining":
            # flat, then a decline that starts at a random point (a product losing relevance)
            cp = rng.integers(T // 4, T // 2)
            life[i, cp:] = -rng.uniform(0.25, 0.6) * (np.arange(T - cp) / 365.25)
        else:
            launch_day[i] = rng.integers(120, T // 2)
            ramp = rng.uniform(45, 120)
            x = (np.arange(T) - launch_day[i]) / ramp
            life[i] = np.log(np.clip(1 / (1 + np.exp(-4 * (x - 0.5))), 1e-6, None))
            life[i, : launch_day[i]] = -np.inf  # not sold before launch
    lo, hi = np.array([CATEGORIES[c][5] for c in cat_of]).T
    base_price = np.round(lo + (hi - lo) * rng.random(I), 2)
    elasticity = np.array([CATEGORIES[c][6] for c in cat_of]) * rng.uniform(0.8, 1.2, I)
    supplier_of = np.array([CATEGORIES[c][7] for c in cat_of])

    # ---- stores -----------------------------------------------------------------------------
    size = rng.lognormal(0, 0.35, S)
    size /= np.median(size)
    store_trend = rng.normal(0.03, 0.04, S)
    regional_amp = rng.uniform(0.8, 1.2, S)
    store_week = 1 + rng.normal(0, 0.03, (S, 7))

    # ---- calendar effects per category (C x T) ----------------------------------------------
    weekly = np.array([CATEGORIES[c][1] for c in range(len(CATEGORIES))])          # C x 7
    amp = np.array([c[2] for c in CATEGORIES])
    peak = np.array([c[3] for c in CATEGORIES])
    season = amp[:, None] * np.cos(2 * np.pi * (doy[None, :] - peak[:, None]) / 365.25)  # log scale
    hol = holiday_calendar(dates)
    hol_sens = np.array([c[4] for c in CATEGORIES])
    holiday_eff = np.zeros((len(CATEGORIES), T))
    closed = np.zeros(T, bool)
    for t, d in enumerate(dates):
        name = hol.get(d)
        if name and "Christmas" in name and "observed" not in name:
            closed[t] = True
        elif name and "Thanksgiving" in name:
            holiday_eff[:, t] = np.log(0.55)
        elif name:
            holiday_eff[:, t] = np.log(hol_sens) * 0.6
        # build-up in the three days before a holiday, strongest the day before
        for ahead, w in ((1, 1.0), (2, 0.55), (3, 0.3)):
            nxt = hol.get(d + pd.Timedelta(days=ahead))
            if nxt and "observed" not in nxt:
                holiday_eff[:, t] += w * np.log(hol_sens)
        if d.month == 11 and d.day_of_week == 4 and 22 <= d.day <= 28:  # Thanksgiving -> Black Friday next day
            if t + 1 < T:
                holiday_eff[:, t + 1] += np.log(1.0 + 0.6 * (hol_sens - 0.9))
    month_start = np.isin(dates.day.to_numpy(), (1, 2, 3)).astype(float) * 0.04  # pay-day effect

    # ---- promotions (chain-wide, planned) ---------------------------------------------------
    depth = np.zeros((I, T))
    promo_rows = []
    for i in range(I):
        n = rng.poisson(cfg.promotions_per_item_year * cfg.years)
        for _ in range(n):
            st = int(rng.integers(0, T - 3))
            ln = int(rng.integers(3, 15))
            d = float(rng.choice([0.1, 0.15, 0.2, 0.25, 0.3, 0.4]))
            depth[i, st:st + ln] = np.maximum(depth[i, st:st + ln], d)
            promo_rows.append({"item": i + 1, "start": str(dates[st].date()),
                               "end": str(dates[min(st + ln, T) - 1].date()), "discount": d})
    lift = -elasticity[:, None] * np.log1p(-depth) * 0.85  # log lift of the price cut
    # post-promotion dip: customers stocked up; 7 days after each promotion end
    dip = np.zeros((I, T))
    ends = (depth[:, :-1] > 0) & (depth[:, 1:] == 0)
    for i, t in zip(*np.nonzero(ends)):
        k = np.arange(1, 8)
        tt = t + k
        ok = tt < T
        dip[i, tt[ok]] += np.log(1 - 0.18 * depth[i, t] / 0.3 * np.exp(-(k[ok] - 1) / 3))

    # ---- assemble the mean demand for every (store, item) series -----------------------------
    n = S * I
    s_idx = np.repeat(np.arange(S), I)
    i_idx = np.tile(np.arange(I), S)
    c_idx = cat_of[i_idx]
    log_mu = (np.log(popularity[i_idx] * size[s_idx])[:, None]
              + life[i_idx] + store_trend[s_idx][:, None] * years_elapsed[None, :]
              + np.log(weekly[c_idx][:, dow] * store_week[s_idx][:, dow])
              + season[c_idx] * regional_amp[s_idx][:, None]
              + holiday_eff[c_idx] + month_start[None, :]
              + lift[i_idx] + dip[i_idx]
              + ar1_noise(rng, n, T, phi=0.9, sigma=0.045))

    # store shocks: storms/closures (demand collapses, then partial catch-up the next day)
    events = []
    for s in range(S):
        for _ in range(rng.poisson(cfg.store_shocks_per_year * cfg.years)):
            t = int(rng.integers(0, T - 4))
            ln = int(rng.integers(1, 4))
            rows = s_idx == s
            log_mu[np.ix_(rows, np.arange(t, t + ln))] += np.log(rng.uniform(0.1, 0.4))
            log_mu[rows, t + ln] += np.log(1.25)
            events.append({"type": "store_disruption", "store": s + 1, "start": str(dates[t].date()), "days": ln})
    # viral spikes: one product jumps across all stores and decays over ~2 weeks
    for _ in range(rng.poisson(cfg.viral_events_per_year * cfg.years)):
        i = int(rng.integers(0, I))
        t = int(rng.integers(0, T - 30))
        k = np.arange(30)
        bump = np.log1p(rng.uniform(0.6, 1.5) * np.exp(-k / 6.0))
        log_mu[np.ix_(i_idx == i, t + k)] += bump
        events.append({"type": "viral_spike", "item": i + 1, "start": str(dates[t].date())})

    mu = np.exp(log_mu)
    mu[:, closed] = 0.0
    sales = neg_binomial(rng, mu, cfg.dispersion)

    # supply stock-outs: the shelf is empty for a few days, so observed sales are censored
    stockout = np.zeros((n, T), bool)
    for r in range(n):
        for _ in range(rng.poisson(cfg.stockouts_per_series_year * cfg.years)):
            t = int(rng.integers(0, T - 10))
            stockout[r, t:t + int(rng.integers(2, 8))] = True
    sales[stockout] = (sales[stockout] * rng.uniform(0, 0.15, int(stockout.sum()))).astype(np.int64)
    events.append({"type": "stockout_days", "count": int(stockout.sum())})

    price = base_price[i_idx][:, None] * (1 - depth[i_idx])
    df = pd.DataFrame({
        "date": np.tile(dates, n),
        "store": np.repeat(s_idx + 1, T),
        "item": np.repeat(i_idx + 1, T),
        "sales": sales.ravel(),
        "known_event": depth[i_idx].ravel(),
        "price": np.round(price.ravel(), 2),
    })
    launched = (launch_day[i_idx] < 0)[:, None] | (np.arange(T)[None, :] >= launch_day[i_idx][:, None])
    df = df[launched.ravel()].reset_index(drop=True)  # no rows before a product exists

    items = [{"item": i + 1, "name": f"{CATEGORIES[cat_of[i]][0]} product {i + 1:02d}",
              "category": CATEGORIES[cat_of[i]][0], "category_id": int(cat_of[i]) + 1,
              "base_price": float(base_price[i]), "price_elasticity": round(float(elasticity[i]), 3),
              "lifecycle": str(kinds[i]), "launch_date": str(dates[launch_day[i]].date()) if launch_day[i] >= 0 else None,
              "supplier": SUPPLIERS[supplier_of[i]][0],
              "lead_time_mean_days": SUPPLIERS[supplier_of[i]][1],
              "lead_time_std_days": SUPPLIERS[supplier_of[i]][2]} for i in range(I)]
    stores = [{"store": s + 1, "name": STORE_NAMES[s % len(STORE_NAMES)], "size_factor": round(float(size[s]), 3),
               "annual_trend": round(float(store_trend[s]), 4)} for s in range(S)]
    meta = {
        "name": f"Synthetic retail demand (seed {cfg.seed})",
        "kind": "synthetic_retail",
        "generator": GENERATOR_VERSION,
        "config": asdict(cfg),
        "description": "Simulated daily unit sales for a multi-store grocery and general-merchandise "
                       "retailer, from a structural demand model (see 'process').",
        "process": __doc__.strip(),
        "schema": {
            "date": "Calendar day", "store": "Store id (1..n_stores)", "item": "Product id (1..n_items)",
            "sales": "Units sold (censored during stock-outs)",
            "known_event": "Promotion depth known in advance (0 = full price, 0.3 = 30% off)",
            "price": "Shelf price after promotion",
        },
        "known_event_meaning": "promotion discount depth",
        "entities": {"stores": stores, "items": items,
                     "categories": [{"category_id": k + 1, "name": c[0]} for k, c in enumerate(CATEGORIES)],
                     "suppliers": [{"name": n_, "lead_time_mean_days": m, "lead_time_std_days": sd}
                                   for n_, m, sd in SUPPLIERS]},
        "events": {"promotions": len(promo_rows), "store_disruptions": sum(e["type"] == "store_disruption" for e in events),
                   "viral_spikes": sum(e["type"] == "viral_spike" for e in events),
                   "stockout_series_days": int(stockout.sum()),
                   "store_closed_days": [str(d.date()) for d in dates[closed]],
                   "holidays": "US federal holidays with pre-holiday build-up; stores closed on Christmas Day"},
        "promotions": promo_rows[:2000],
    }
    return df, meta, {}
