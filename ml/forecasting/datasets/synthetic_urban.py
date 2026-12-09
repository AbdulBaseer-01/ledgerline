"""Synthetic urban infrastructure inventory: material consumption at municipal depots.

A city's operating departments draw materials from depot warehouses. Daily
consumption of a material at a depot comes from:

    routine use          base rate x depot size x department weight x working-day pattern
    seasonal demand      material-specific season (road salt in winter, asphalt in summer, ...)
    maintenance cycles   scheduled maintenance every N days per material (planned in advance)
    project consumption  capital projects draw extra material for weeks, ramping up and down (planned)
    emergencies          storms, floods, heat waves and main breaks: city-wide spikes, not known in advance
    public holidays      crews off, consumption close to zero
    budget trend         slow growth or contraction per department
    procurement          a reorder-point policy with random supplier lead times and delay episodes;
                         when a depot runs out, recorded consumption is capped by available stock

``known_event`` is the planned-work intensity for the day (1 = scheduled
maintenance, 0.6 = active capital project, 0 = none), which is known ahead of time.
``procurement.csv`` lists every purchase order with its promised and actual lead time.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd

from .common import ar1_noise, holiday_calendar, neg_binomial

GENERATOR_VERSION = "urban-1.0"

DEPARTMENTS = ["Roads & Highways", "Water & Sewer", "Parks & Forestry", "Street Lighting", "Facilities", "Sanitation"]
SEASONS = {  # (peak day of year, amplitude on log scale); winter peaks wrap around new year
    "winter": (15, 1.4), "summer": (200, 0.8), "spring": (110, 0.9), "autumn": (290, 0.7), "none": (0, 0.0),
}
EMERGENCIES = {  # type: (months it can happen in, materials it hits, spike multiplier range)
    "winter storm": ((12, 1, 2, 3), ("Road salt", "Cold patch asphalt", "Pipe repair clamps", "Sand (grit)"), (3, 8)),
    "flood": ((3, 4, 5, 9, 10), ("Sandbags", "Absorbent granules", "Drainage pipe 300mm"), (4, 10)),
    "heat wave": ((6, 7, 8), ("Water main pipe 150mm", "Pipe repair clamps", "Chlorine tablets"), (2, 4)),
    "wind storm": ((10, 11, 12, 1, 2, 3), ("Tree stakes", "LED streetlight fixture", "Power cable (m)", "Fuses"), (3, 6)),
}
# name, department, unit, base daily use (median depot), season, maintenance cycle days (0 = none),
# supplier lead time mean, lead time std, unit cost
MATERIALS = [
    ("Road salt", 0, "tonne", 6.0, "winter", 0, 10, 4, 95.0),
    ("Sand (grit)", 0, "tonne", 3.0, "winter", 0, 7, 2, 40.0),
    ("Cold patch asphalt", 0, "bag", 9.0, "spring", 0, 8, 2, 18.0),
    ("Hot mix asphalt", 0, "tonne", 4.0, "summer", 28, 5, 2, 120.0),
    ("Traffic paint", 0, "litre", 12.0, "summer", 56, 14, 4, 9.5),
    ("Sign posts", 0, "each", 1.5, "none", 0, 21, 6, 65.0),
    ("Water main pipe 150mm", 1, "metre", 8.0, "summer", 0, 30, 9, 48.0),
    ("Pipe repair clamps", 1, "each", 3.5, "winter", 0, 12, 4, 85.0),
    ("Hydrant parts kit", 1, "kit", 1.2, "none", 91, 25, 7, 210.0),
    ("Chlorine tablets", 1, "kg", 10.0, "summer", 14, 9, 3, 6.0),
    ("Drainage pipe 300mm", 1, "metre", 4.0, "spring", 0, 28, 8, 75.0),
    ("Fertiliser", 2, "bag", 7.0, "spring", 0, 10, 3, 22.0),
    ("Mulch", 2, "cubic m", 5.0, "spring", 0, 6, 2, 35.0),
    ("Grass seed", 2, "kg", 6.0, "autumn", 0, 12, 3, 8.0),
    ("Tree stakes", 2, "each", 4.0, "autumn", 0, 15, 4, 4.5),
    ("LED streetlight fixture", 3, "each", 2.5, "none", 28, 35, 10, 260.0),
    ("Power cable (m)", 3, "metre", 20.0, "none", 0, 21, 6, 3.2),
    ("Fuses", 3, "each", 6.0, "winter", 0, 7, 2, 2.5),
    ("HVAC filters", 4, "each", 3.0, "none", 91, 14, 4, 18.0),
    ("Interior paint", 4, "litre", 5.0, "summer", 0, 7, 2, 14.0),
    ("Light bulbs", 4, "each", 8.0, "none", 30, 5, 1, 1.8),
    ("Waste bags", 5, "roll", 25.0, "summer", 0, 6, 2, 3.0),
    ("Absorbent granules", 5, "bag", 2.0, "none", 0, 9, 3, 16.0),
    ("Sandbags", 5, "each", 3.0, "spring", 0, 14, 5, 2.2),
]
DEPOTS = ["Central Depot", "North Yard", "East Works", "South Depot", "West Yard", "Harbour Depot",
          "Airport Road Depot", "Riverside Works"]


@dataclass
class UrbanConfig:
    seed: int = 7
    n_warehouses: int = 5
    n_materials: int = 24
    start_date: str = "2022-01-01"
    years: int = 3
    projects_per_year: float = 10.0
    emergencies_per_year: float = 6.0
    delay_episodes_per_year: float = 2.0
    dispersion: float = 6.0

    def validate(self) -> "UrbanConfig":
        if not 2 <= self.n_warehouses <= len(DEPOTS):
            raise ValueError(f"n_warehouses must be between 2 and {len(DEPOTS)}")
        if not 6 <= self.n_materials <= len(MATERIALS):
            raise ValueError(f"n_materials must be between 6 and {len(MATERIALS)}")
        if not 2 <= self.years <= 5:
            raise ValueError("years must be between 2 and 5")
        pd.Timestamp(self.start_date)
        return self


def _season_curve(kind: str, doy: np.ndarray) -> np.ndarray:
    peak, amp = SEASONS[kind]
    if amp == 0:
        return np.zeros(len(doy))
    # a sharpened cosine so peak seasons are concentrated (salt is a winter-only material)
    c = np.cos(2 * np.pi * (doy - peak) / 365.25)
    return amp * (np.exp(1.5 * c) - np.exp(1.5 * 0)) / (np.exp(1.5) - 1)


def generate_urban(cfg: UrbanConfig) -> tuple[pd.DataFrame, dict, dict[str, pd.DataFrame]]:
    cfg.validate()
    rng = np.random.default_rng(cfg.seed)
    dates = pd.date_range(cfg.start_date, periods=int(round(365.25 * cfg.years)), freq="D")
    T, W = len(dates), cfg.n_warehouses
    mats = MATERIALS[: cfg.n_materials]
    M = len(mats)
    dow = dates.day_of_week.to_numpy()
    doy = dates.day_of_year.to_numpy()
    yrs = np.arange(T) / 365.25

    depot_size = rng.lognormal(0, 0.4, W)
    depot_size /= np.median(depot_size)
    dept_weight = rng.uniform(0.6, 1.4, (W, len(DEPARTMENTS)))  # depots specialise
    dept_trend = rng.normal(0.02, 0.05, len(DEPARTMENTS))        # budget growth per department
    working = np.array([1.0, 1.08, 1.1, 1.06, 0.95, 0.22, 0.08])  # Mon..Sun
    hol = holiday_calendar(dates)
    is_hol = np.array([d in hol for d in dates])

    n = W * M
    w_idx = np.repeat(np.arange(W), M)
    m_idx = np.tile(np.arange(M), W)
    dept = np.array([m[1] for m in mats])[m_idx]
    base = np.array([m[3] for m in mats])[m_idx]
    log_mu = (np.log(base * depot_size[w_idx] * dept_weight[w_idx, dept])[:, None]
              + np.log(working[dow])[None, :]
              + np.vstack([_season_curve(mats[m][4], doy) for m in m_idx])
              + dept_trend[dept][:, None] * yrs[None, :]
              + ar1_noise(rng, n, T, phi=0.8, sigma=0.08))
    log_mu[:, is_hol] += np.log(0.12)

    planned = np.zeros((n, T))
    # maintenance cycles: a 2-day maintenance window every `cycle` days, offset per depot
    for r in range(n):
        cycle = mats[m_idx[r]][5]
        if cycle:
            off = int(rng.integers(0, cycle))
            for t in range(off, T, cycle):
                t2 = t + (7 - dow[t] if dow[t] >= 5 else 0)  # moved to Monday if it falls on a weekend
                for k in range(2):
                    if t2 + k < T:
                        planned[r, t2 + k] = 1.0
                        log_mu[r, t2 + k] += np.log(2.6)
    # capital projects: weeks of extra consumption with a ramp up and down
    projects = []
    for _ in range(rng.poisson(cfg.projects_per_year * cfg.years)):
        w = int(rng.integers(0, W))
        m = int(rng.integers(0, M))
        st = int(rng.integers(0, T - 20))
        ln = int(rng.integers(14, 70))
        r = w * M + m
        k = np.arange(min(ln, T - st))
        shape = np.sin(np.pi * (k + 0.5) / ln) ** 0.6
        extra = rng.uniform(0.6, 2.0)
        log_mu[r, st + k] += np.log1p(extra * shape)
        planned[r, st + k] = np.maximum(planned[r, st + k], 0.6)
        projects.append({"warehouse": w + 1, "material": m + 1, "start": str(dates[st].date()), "days": int(len(k)),
                         "extra_share_at_peak": round(float(extra), 2)})
    # emergencies: city-wide, unplanned
    emergencies = []
    names = [m[0] for m in mats]
    for _ in range(rng.poisson(cfg.emergencies_per_year * cfg.years)):
        kind = rng.choice(list(EMERGENCIES))
        months, hit, (lo, hi) = EMERGENCIES[kind]
        cand = np.nonzero(np.isin(dates.month.to_numpy(), months))[0]
        cand = cand[cand < T - 5]
        if not len(cand):
            continue
        t = int(rng.choice(cand))
        ln = int(rng.integers(1, 5))
        mult = rng.uniform(lo, hi)
        affected = [names.index(h) for h in hit if h in names]
        for m in affected:
            rows = m_idx == m
            decay = np.exp(-np.arange(ln + 3) / max(ln, 1))
            for k, dcy in enumerate(decay):
                if t + k < T:
                    log_mu[rows, t + k] += np.log1p((mult - 1) * dcy * rng.uniform(0.6, 1.0, rows.sum()))
        emergencies.append({"type": str(kind), "start": str(dates[t].date()), "days": ln,
                            "materials": [names[m] for m in affected], "multiplier": round(float(mult), 2)})

    demand = neg_binomial(rng, np.exp(log_mu), cfg.dispersion)

    # procurement: (s, Q) policy per depot-material with random lead times and delay episodes
    lt_mean = np.array([m[6] for m in mats])[m_idx].astype(float)
    lt_std = np.array([m[7] for m in mats])[m_idx].astype(float)
    delay_factor = np.ones(T)
    delays = []
    for _ in range(rng.poisson(cfg.delay_episodes_per_year * cfg.years)):
        st = int(rng.integers(0, T - 30))
        ln = int(rng.integers(20, 75))
        f = rng.uniform(1.6, 3.0)
        delay_factor[st:st + ln] = np.maximum(delay_factor[st:st + ln], f)
        delays.append({"start": str(dates[st].date()), "days": ln, "lead_time_multiplier": round(float(f), 2)})
    avg = demand[:, : min(180, T)].mean(axis=1) + 0.1
    rop = avg * (lt_mean + 1.0 * lt_std + 5)
    qty = np.ceil(avg * 30)
    stock = rop + qty
    arrivals = np.zeros((n, T + 400))
    on_order = np.zeros(n)
    consumed = np.zeros((n, T), dtype=np.int64)
    stockout = np.zeros((n, T), bool)
    orders = []
    for t in range(T):
        stock += arrivals[:, t]
        on_order -= arrivals[:, t]
        use = np.minimum(demand[:, t], np.floor(stock))
        stockout[:, t] = demand[:, t] > stock
        consumed[:, t] = use
        stock -= use
        need = (stock + on_order) <= rop
        for r in np.nonzero(need)[0]:
            promised = max(1, int(round(lt_mean[r])))
            actual = max(1, int(round(rng.normal(lt_mean[r], lt_std[r]) * delay_factor[t])))
            arrivals[r, t + actual] += qty[r]
            on_order[r] += qty[r]
            orders.append({"order_date": str(dates[t].date()), "warehouse": int(w_idx[r]) + 1,
                           "material": int(m_idx[r]) + 1, "quantity": int(qty[r]), "promised_lead_days": promised,
                           "actual_lead_days": actual, "delay_days": actual - promised})

    df = pd.DataFrame({
        "date": np.tile(dates, n), "store": np.repeat(w_idx + 1, T), "item": np.repeat(m_idx + 1, T),
        "sales": consumed.ravel(), "known_event": planned.ravel(), "stockout": stockout.ravel().astype(int),
    })
    procurement = pd.DataFrame(orders)
    meta = {
        "name": f"Synthetic urban inventory (seed {cfg.seed})",
        "kind": "synthetic_urban",
        "generator": GENERATOR_VERSION,
        "config": asdict(cfg),
        "description": "Simulated daily material consumption at municipal depot warehouses, for "
                       "infrastructure departments. Kept separate from retail data.",
        "process": __doc__.strip(),
        "schema": {
            "date": "Calendar day", "store": "Depot warehouse id", "item": "Material id",
            "sales": "Units of material consumed (capped by stock on hand)",
            "known_event": "Planned work intensity known in advance (1 = scheduled maintenance, 0.6 = capital project)",
            "stockout": "1 if demand exceeded stock on hand that day",
        },
        "field_mapping": {"store": "warehouse", "item": "material", "sales": "consumption"},
        "known_event_meaning": "planned maintenance or project work",
        "entities": {
            "departments": [{"department_id": k + 1, "name": d, "annual_budget_trend": round(float(dept_trend[k]), 4)}
                            for k, d in enumerate(DEPARTMENTS)],
            "warehouses": [{"store": w + 1, "name": DEPOTS[w], "size_factor": round(float(depot_size[w]), 3)}
                           for w in range(W)],
            "items": [{"item": k + 1, "name": m[0], "department": DEPARTMENTS[m[1]], "category": DEPARTMENTS[m[1]],
                       "category_id": m[1] + 1, "unit": m[2], "season": m[4], "maintenance_cycle_days": m[5] or None,
                       "lead_time_mean_days": m[6], "lead_time_std_days": m[7], "unit_cost": m[8]}
                      for k, m in enumerate(mats)],
        },
        "events": {"projects": len(projects), "emergencies": len(emergencies), "delay_episodes": len(delays),
                   "purchase_orders": len(orders), "stockout_series_days": int(stockout.sum()),
                   "late_orders": int(sum(o["delay_days"] > 0 for o in orders))},
        "projects": projects, "emergency_log": emergencies, "delay_log": delays,
    }
    return df, meta, {"procurement.csv": procurement}
