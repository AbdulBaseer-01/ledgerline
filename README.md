# Ledgerline: inventory intelligence platform

Ledgerline forecasts demand for every product at every stock location, then turns those
forecasts into planning decisions:
- reorder points
- order quantities
- stockout dates
- purchase orders

Forecasts come from four forecasting engines (Seasonal, Trend, Product and a stacking Super
Model) and the original single XGBoost model, all trained on five years of daily sales
history. Every model is evaluated on identical chronological windows, the production model is
chosen on validation error alone, and every accuracy figure in the app is read from the
training artifacts.

It is a working application, not a mock-up: stock moves only through a ledger, purchase
orders move through an approval workflow, and the model can be retrained from the UI.

| Area | What it does |
|---|---|
| Dashboard | KPIs, historical vs forecast demand, stock health, stockout risk, recommendations and insights, filtered by date range. |
| Inventory | Stock by product and location with status, stock adjustments, sales, and the full movement ledger. |
| Products | Catalogue CRUD. Each product has a profile with forecast, seasonality, weekday pattern, per-location reorder math and history. |
| Purchase orders | Draft → Pending → Approved → Ordered → Received (or Cancelled), with partial receipts that post to the ledger. |
| Suppliers | Lead times, contacts, order history and on-time delivery rate. |
| Forecasting centre | 7–90 day forecasts per product and location from the production model or any engine, all four engines side by side, 80/95% intervals, an out-of-sample backtest, top movers and forecast runs. |
| Super Model | The three specialist forecasts and the ensemble, actual vs predicted on held-out windows, the combination weights, meta-learner candidates and an evidence-based verdict on whether stacking helps. |
| Seasonal / Sales trend / Product demand | One page per engine: weekday, month and holiday patterns; growing, stable and declining products judged like-for-like; product rankings, revenue, volatility and location split. |
| Datasets | Public, business and generated synthetic datasets with configuration, provenance and checksums; generate, delete and train the engines on any of them. |
| Replenishment | Safety stock, reorder point, order-up-to level and quantity for every position, with editable quantities. Turns selected lines into purchase orders grouped by supplier. |
| Analytics | Trends, category mix, weekday and monthly seasonality, year-over-year change, product performance and product comparison. |
| Model registry | The original model and the four engines per dataset (algorithm, data, dates, records, MAE, RMSE, WAPE, sMAPE, periods, horizon, version, status), an evaluation comparison on identical windows, the original model's details, all versions, activation and training. |
| Settings | Business date and currency, forecasting defaults, replenishment policy, categories and locations. |

## Architecture

```
┌──────────────────────────┐   JSON over HTTP (REST, JWT bearer)   ┌──────────────────────────────┐
│ ims-frontend             │ ────────────────────────────────────▶ │ backend (FastAPI)            │
│ Next.js 16 App Router    │                                       │ routers → services → SQLAlch. │
│ React 19, Tailwind 4,    │ ◀──────────────────────────────────── │ Pydantic validation, logging  │
│ Recharts, lucide-react   │                                       │ Swagger at /docs              │
└──────────────────────────┘                                       └──────┬──────────────┬────────┘
                                                                          │              │ imports
                                                         SQLite / Postgres│              ▼
                                                     ┌────────────────────▼───┐  ┌──────────────────────┐
                                                     │ database               │  │ ml/forecasting        │
                                                     │ products, stock ledger,│  │ cleaning, features,   │
                                                     │ daily sales, POs,      │  │ models, metrics,      │
                                                     │ forecasts, model       │  │ training, inference   │
                                                     │ versions, settings     │  └─────────┬────────────┘
                                                     └────────────────────────┘            │ joblib + JSON
                                                                                  ┌────────▼────────────┐
                                                                                  │ ml/artifacts/<ver>/  │
                                                                                  └─────────────────────┘
```

The backend and frontend communicate as follows:

- **Browser to API.** The frontend is a client-rendered Next.js app. After sign-in it stores
  the JWT in `localStorage` and calls the REST API under `/api` with `Authorization: Bearer
  <token>`. Every page reads live data from the API; no page uses static JSON or hardcoded
  figures.
- **API to ML.** The backend imports the `forecasting` package (`ml/`, installed in editable
  mode). Forecasting loads the active model artifact from `ml/artifacts/<version>/`. It
  forecasts every dataset-linked product and location from the business date, using only
  sales before that date. The results are stored in the `forecasts` table as a *forecast
  run*.
- **Planning.** Replenishment, the dashboard, insights and analytics are computed on request
  from the database and the latest forecast run. Daily sales are cached in memory as a pandas
  frame. The cache is invalidated by a version counter that increments whenever a sale is
  recorded.
- **Four engines.** `POST /api/models/train` trains a *suite* (all four engines plus the
  original model under one protocol) in a background thread and reports progress through
  `/api/models/jobs`. Engine forecasts for the business date are computed from the active
  suite's artifacts and cached until sales or the business date change.
- **Retraining.** `POST /api/models/retrain` trains in a background thread on all daily
  sales before the business date: the dataset plus sales recorded in the app. It writes a
  new artifact, registers the version and its metrics, and hands it to the promotion policy
  (below). If it is promoted, the new forecasts become visible in the same database commit.
- **Promotion policy.** A new model replaces the production model only if its validation
  WAPE is at least `IMS_PROMOTION_MARGIN_WAPE` points (default 0.25) lower than the
  incumbent's on the same validation windows, and lower in every validation window.
  Otherwise the incumbent stays. Test metrics are never an input. Every decision (engine
  training, original-model retrain, manual activation) is stored with the versions, the
  validation scores and the reason, and listed under Model registry → Production decisions
  and `GET /api/models/decisions`.

### Repository layout

```
backend/        FastAPI app (app/), Alembic migrations, pytest suite (tests/)
  app/routers/  HTTP endpoints, one module per area
  app/services/ business logic: ledger, purchasing, forecasting, replenishment,
                analytics, insights, model registry, settings
  app/seed.py   creates the schema, loads the dataset and the demo business
ml/             forecasting package (forecasting/), tests, trained artifacts, reports
  forecasting/engines/   the four engines, direct features, meta-learners, suite pipeline
  forecasting/datasets/  seeded synthetic retail and urban inventory generators
data/           dataset (raw/train.csv, not committed), synthetic/ (generated), documentation
ims-frontend/   Next.js app (src/app pages, src/components, src/lib), unit and e2e tests
```

## Real data and simulated data

| Data | Origin | Where it shows |
|---|---|---|
| Daily unit sales, 2013–2017, 10 stores × 50 items (913,000 rows) | **Real dataset**: Kaggle *Store Item Demand Forecasting Challenge*. See [data/README.md](data/README.md). | Sales history, analytics, model training, backtests, forecasts |
| Model metrics, intervals, feature importance | **Computed** by the training pipeline from the dataset | Model registry, forecasting, every accuracy number |
| Product names, categories, prices, suppliers, lead times, location names | **Simulated demo catalogue**, mapped 1:1 onto the dataset's anonymous item and store ids | Everywhere, marked with a *Demo data* tag |
| Opening stock, demo purchase orders, 12 demo sales on the business date | **Simulated** by the seed, labelled "(simulated demo …)" in the ledger | Inventory, purchase orders |
| Anything you create in the app | **User data** (`data_origin = user`) | Marked *Added in app* |

The dataset contains units only, with no prices. Revenue figures are therefore units × the demo list
price, and the Analytics page says so.

The **business date** (default 1 January 2018, the day after the dataset ends) is what the app
treats as "today". Change it in Settings. Forecasts are regenerated from the new date.

## Running it

Prerequisites: Python 3.11+ (developed on 3.14), Node.js 22.18+ or 24, and the dataset at
`data/raw/train.csv` (download instructions in [data/README.md](data/README.md)).

### 1. Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate    macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt       # also installs ../ml in editable mode
python -m app.seed --reset            # schema + dataset + demo business; trains a model if none exists (~1 min)
uvicorn app.main:app --port 8000      # add --reload --reload-dir app while developing
```

- API: http://localhost:8000/api
- Swagger UI: http://localhost:8000/docs
- Health check: http://localhost:8000/api/health

### 2. Frontend

```bash
cd ims-frontend
npm install
npm run dev          # http://localhost:3000
# production: npm run build && npm start
```

Sign in with the demo account **admin@demo.local / demo1234**.

### Configuration

Copy `.env.example` to `.env` at the repository root (backend) and
`ims-frontend/.env.example` to `ims-frontend/.env.local` (frontend). Every setting has a
working default for local use.

| Variable | Default | Purpose |
|---|---|---|
| `IMS_DATABASE_URL` | SQLite file `backend/ims.db` | Any SQLAlchemy URL. For PostgreSQL, install a driver (`pip install "psycopg[binary]"`) and use `postgresql+psycopg://user:pass@host/db`. |
| `IMS_SECRET_KEY` | dev-only value | JWT signing key. **Set a long random value in production.** |
| `IMS_ACCESS_TOKEN_MINUTES` | `720` | Session length |
| `IMS_CORS_ORIGINS` | `http://localhost:3000,…` | Comma-separated origins allowed to call the API |
| `IMS_ARTIFACTS_DIR` | `<repo>/ml/artifacts` | Where model versions are stored |
| `IMS_DATASET_PATH` | `<repo>/data/raw/train.csv` | Dataset used by the seed and the training CLI |
| `IMS_SYNTHETIC_DIR` | `<repo>/data/synthetic` | Where generated synthetic datasets are written |
| `IMS_LOG_LEVEL` | `INFO` | Backend log level |
| `IMS_PROMOTION_MARGIN_WAPE` | `0.25` | Validation-WAPE improvement (points) a challenger needs to replace the production model |
| `IMS_PROMOTION_REQUIRE_EVERY_WINDOW` | `true` | Also require a lower WAPE in every validation window |
| `NEXT_PUBLIC_API_URL` | `http://localhost:8000/api` | API base URL used by the browser |

SQLite is the default because it needs no setup. The schema is created through Alembic
migrations (`alembic upgrade head`, run by the seed). After pulling a change that adds a
migration, run `alembic upgrade head` from `backend/` on an existing database. It uses only portable types, and row
locks (`SELECT … FOR UPDATE`) are applied on PostgreSQL.

## The four forecasting engines

The original model (below) is kept unchanged as the baseline. Four engines are added on top
of it in `ml/forecasting/engines`. Each specialist engine compares three candidate
algorithms and keeps the one with the lowest validation error:

| Engine | Looks at | Candidates |
|---|---|---|
| 01 Seasonal | calendar, holidays, annual season, last year's same days, month and weekday indices | SARIMAX(2,0,1)(0,1,1,7) and Holt-Winters exponential smoothing on product totals (split to locations by recent share), XGBoost with calendar features |
| 02 Trend | lags, rolling and exponential means, momentum ratios, year-on-year growth, slope, volatility | LightGBM, XGBoost, random forest |
| 03 Product | product, location and category identity, popularity and share, rank, lifecycle age, intermittency, promotion response | CatBoost (native categoricals), random forest, histogram gradient boosting |
| 04 Super Model | the three specialists' out-of-fold forecasts and their interaction with the horizon | Ridge, non-negative ElasticNet, inverse-WAPE weighted average |

The machine-learning candidates are *direct* multi-horizon models: one row per (series,
forecast origin, days ahead), built only from sales before the origin, with the target
normalised by the series' 91-day level. No forecast feeds on another forecast.

### Protocol (no leakage)

Six 90-day origins end on the last day of data. Each model at an origin is trained only on
days before it.

1. **Meta-training origins** (2): the specialists forecast them out of fold, giving the Super
   Model rows to learn from.
2. **Validation origins** (2): choose each engine's algorithm, the meta-learner and the
   production model.
3. **Test origins** (2): reported only, never used to choose anything.

A meta-learner at origin *O* is fitted only on forecast windows that ended before *O*
(`super.training_windows` in `suite.json` lists them). The original model is retrained at
the validation and test origins with its original settings, so all five models are compared
on identical windows. **Production candidate:** lowest pooled validation WAPE among the
original model, the three engines and the Super Model. When the suite is registered, the
promotion policy decides whether that candidate replaces the production model: the
incumbent's model type, refitted in the same suite, stands for it on the same validation
windows. The report then states whether the Super Model beat the best single model on test,
and by how much, whichever way it went. A suite trained
on synthetic data is recorded for comparison and can never serve forecasts.

### Results

Daily, per product and location, both test windows pooled. Public dataset suite
`suite-20261207-103611` (913,000 rows, 500 series; test 5 Jul – 31 Dec 2017, the same
windows as the original model's holdout):

| Model | Selected algorithm | Validation WAPE | Test WAPE | Test sMAPE | Test MAE | Test RMSE | Test bias |
|---|---|---:|---:|---:|---:|---:|---:|
| **Super Model (lowest validation)** | weighted average | **10.47%** | 10.24% | 11.84% | 6.25 | 8.10 | +0.86% |
| Seasonal | XGBoost (calendar) | 10.47% | 10.20% | 11.79% | 6.23 | 8.07 | +1.26% |
| Original model | XGBoost recursive | 10.49% | **9.99%** | 11.58% | 6.10 | 7.91 | +0.32% |
| Product | CatBoost | 10.73% | 10.08% | 11.66% | 6.16 | 8.00 | −0.58% |
| Trend | XGBoost | 10.93% | 11.58% | 13.13% | 7.07 | 9.29 | +1.99% |

**Verdict:** the Super Model's test WAPE is 0.25 points *higher* than the best single model
(the original model). Validation picked it by 0.02 points over the original model, which is
within noise. On this very regular dataset, stacking does not beat a well-tuned single
model.

Synthetic benchmarks (benchmarks only, never deployable):

| Dataset | Best single model on test | Super Model on test | Original model on test |
|---|---|---|---|
| Retail, seed 42 (8 × 30, 3 years) | Seasonal (SARIMAX) 31.44% | **30.93%** (0.51 points better) | 34.75% |
| Urban inventory, seed 7 (5 × 24, 3 years) | Trend (random forest) 54.04% | 55.03% (0.99 points worse) | 54.84% |

The synthetic data has promotions, launches, shocks and stock-outs. There the specialist
engines beat the original model clearly (3.3 points on retail). The Super Model helps on
retail and hurts on the intermittent, emergency-driven urban demand. Full reports:
`ml/artifacts/<suite>/evaluation_report.md`.

### Independent benchmark

A second protocol, separate from the six-window suite, checks those results:
[ml/reports/benchmark/BENCHMARK_REPORT.md](ml/reports/benchmark/BENCHMARK_REPORT.md)
covers the protocol, provenance, cutoffs, configurations, every metric and the limitations.

How it works:
- Origins are calendar-quarter starts.
- Every candidate is refitted at every origin on all earlier days.
- Each of the 10 public test windows (Jul 2015 – Dec 2017) gets its own nested choices, made
  only on the two windows before it:
  - simple-baseline hyperparameters;
  - each engine's algorithm;
  - the meta-learner;
  - the production model, by the promotion policy.
- It adds naive, seasonal-naive and moving-average baselines.

Public dataset, pooled over the 10 test windows (500 series × 10 × 90 days):

| Model | Test WAPE | MAE | RMSE | Bias |
|---|---:|---:|---:|---:|
| Original XGBoost | **10.51%** | 6.00 | 7.78 | +0.74% |
| Seasonal engine | 10.66% | 6.09 | 7.89 | +0.04% |
| Super Model | 10.74% | 6.13 | 7.96 | +0.41% |
| Product engine | 11.30% | 6.45 | 8.47 | +1.34% |
| Trend engine | 11.95% | 6.82 | 8.97 | +1.01% |
| Seasonal naive | 15.13% | 8.64 | 11.29 | −5.42% |
| Moving average | 19.65% | 11.22 | 15.02 | −0.95% |
| Naive | 22.74% | 12.98 | 17.29 | +0.90% |
| *Policy choice (0.25-point margin)* | 10.67% | 6.10 | 7.92 | −0.31% |
| *Lowest-validation choice* | 10.61% | 6.06 | 7.87 | −0.25% |

What it shows:
- **The Super Model and the original XGBoost.** The Super Model is 0.23 points worse than
  the original XGBoost.
  - It is lower in 4 of 10 windows and on 42 of 500 series.
  - The week-block bootstrap gives +0.12 to +0.35.
- **Excluding the two windows the original model's design saw**, the ranking holds: original
  10.66%, Seasonal 10.78%, Super 10.83%.
- **The margin policy** changed models 3 times, against 4 for the lowest-validation rule.
  - It cost 0.06 points of test WAPE here.
  - It was lower in none of the 10 windows.
  - The margin was fixed before the benchmark and is not re-tuned on these results.

On the synthetic sets (two test windows each, Q3 and Q4 2024; simulator results, not
real-world validation):
- **Retail:** the Super Model is best at 31.60%, 2.50 points ahead of the original XGBoost,
  in both windows.
- **Urban:** Trend is best at 52.40%; the Super Model scores 52.73% and the original XGBoost
  55.13%.

```bash
cd ml   # with the backend venv active
python -m forecasting.benchmark --data ../data/raw/train.csv --benchmark public          # ~1.5 h first run
python -m forecasting.benchmark --data ../data/synthetic/retail-s42 --benchmark synthetic
python -m forecasting.benchmark --data ../data/synthetic/urban-s7 --benchmark synthetic
python -m forecasting.benchmark --data ../data/raw/train.csv --benchmark public --verify  # refit samples, recompute
python -m forecasting.benchmark --report
```

Fitted forecasts are cached in `ml/artifacts/benchmark/`, so reruns only recompute the
selection and scoring. The benchmark writes only to `ml/reports/benchmark/` and that cache;
it never registers or activates a model.

### Training and registering

- **In the app:** Model registry or Datasets, then *Train engines*, choosing a dataset and a
  budget (standard: anchors every 7 days; fast: every 14). The public suite takes about
  30 minutes on a laptop and a synthetic one about 10. Progress shows while it runs.
- **From the command line:**
  ```bash
  cd backend   # with the venv active
  python -m forecasting.engines.suite --data ../data/raw/train.csv --benchmark public --out ../ml/artifacts
  python -m app.register_model ../ml/artifacts/suite-<stamp>    # applies the promotion policy
  ```
  `python -m app.seed` also registers every suite in `ml/artifacts` and every dataset
  folder in `data/synthetic`. With the promotion policy, a fresh seed keeps the original
  model in production: the public suite's Super Model leads it on validation by only 0.027
  points, below the 0.25-point margin. Databases seeded earlier keep the Super Model, which
  was activated under the previous rule.

Each suite folder holds:
- `suite.json` (protocol, every candidate's metrics, the evaluation, the verdict)
- `evaluation_report.md`
- `stack_holdout.npz` (every model's validation and test forecasts)
- one folder per engine with `model.joblib`, `metadata.json` and `holdout.npz`

The Super Model's artifact references the three engine folders instead of copying them.

## The original model (baseline)

The pipeline lives in `ml/forecasting`:

1. **Cleaning** (`panel.py`):
   - validate columns and drop incomplete rows
   - clip negative sales and sum duplicate rows
   - flag outliers above Q3 + 3·IQR per series (they are flagged, not removed)
   - reindex every store-item series onto a continuous daily calendar
2. **Features** (`features.py`), 37 per day:
   - calendar fields and US holidays
   - lags of 1, 7, 14, 30, 60, 90 and 364 days
   - rolling means over 7, 30, 90 and 365 days
   - volatility, trend and year-over-year ratios
   - seasonal indices
   - item and store levels

   The features for day *t* are computed only from sales on days before *t*. Training and
   inference use the same function, and a test asserts that the two produce identical
   features.
3. **Candidates** (`models.py`):
   - seasonal naive (t − 364)
   - 30-day moving average
   - a multiplicative seasonal profile
   - a global XGBoost model, which predicts sales relative to the 90-day level and forecasts
     recursively up to 90 days ahead
4. **Validation**:
   - rolling-origin backtest, 2 folds × 90 days
   - each fold trains only on data before its origin
   - XGBoost early-stops on the 56 days before the origin
   - candidates are ranked by pooled WAPE, and the winner is refit on all history
5. **Intervals**: empirical quantiles of relative backtest error, by horizon bucket for daily
   values and by window length for totals.

Results for the shipped model `fc-20261207-083650` (daily store-item level, both folds pooled):

| Model | WAPE | sMAPE | MAE | RMSE | Bias |
|---|---:|---:|---:|---:|---:|
| **XGBoost, global recursive (selected)** | **9.99%** | **11.58%** | **6.10** | **7.91** | +0.32% |
| Seasonal profile | 10.19% | 11.78% | 6.22 | 8.05 | +1.80% |
| Seasonal naive | 14.37% | 16.84% | 8.77 | 11.43 | −4.03% |
| Moving average (30 d) | 18.52% | 19.65% | 11.31 | 14.88 | +8.47% |

XGBoost was selected because it has the lowest error on both folds (9.50% and 10.59% WAPE)
and almost no bias. The seasonal profile is a strong, simple runner-up, about 0.2 points
behind. Interval coverage out of sample is 75.1% for the 80% band and 92.3% for the 95%
band; see the limitations below. The full report is in
[ml/reports/evaluation_report.md](ml/reports/evaluation_report.md).

### Retraining

- **In the app**: Model registry → *Retrain original model*.
  - Trains on all sales in the database before the business date (about one minute).
  - Shows progress while it runs.
  - Goes through the promotion policy. Its holdout windows are where its own candidate was
    chosen, so they count as validation. It can only be compared with an original-model
    version in production that was scored on exactly the same windows. Otherwise, or if the
    gain is below the margin, it stays archived and you can activate it by hand. Manual
    activations are recorded as decisions too.
  - The same job is available as `POST /api/models/retrain`.
- **From the command line**, on the dataset file:
  ```bash
  cd backend   # with the venv active
  python -m forecasting.train --data ../data/raw/train.csv --out ../ml/artifacts   # ~50 s
  python -m app.register_model          # register and activate the newest artifact, regenerate forecasts
  ```
  Restart the API afterwards so it reloads the cached model. Training is deterministic: the
  same data gives the same metrics.

Each artifact folder contains:
- `model.joblib`
- `metadata.json` (metrics, folds, parameters, environment)
- `features.json`
- `preprocessing.json` (cleaning report)
- `holdout.npz` (backtest predictions)
- `evaluation_report.md`

## Replenishment logic

Replenishment uses the stored forecast run of the **production model**, whichever engine it
is; the response names it in `forecast_model`. For each product at each location, with lead
time *L* (the product's own, or else the
supplier's) and review period *R*:

| Quantity | Formula |
|---|---|
| Lead-time demand *D_L* | Sum of the daily forecast over the next *L* days |
| Safety stock *SS* | Default: *z(service level)* × σ of *L*-day demand. σ comes from the model's empirical interval for *L*-day totals. Alternative: fixed days of cover × average daily forecast. Never below the product's minimum stock. |
| Reorder point | max(*D_L* + *SS*, product reorder threshold) |
| Order-up-to level *S* | Forecast demand over *L* + *R* days + *SS*, capped at the maximum stock but never below the reorder point |
| Inventory position *IP* | On hand + open purchase orders (drafts included if the setting is on) |
| Order quantity | *S* − *IP*, rounded up to the order multiple, when *IP* ≤ reorder point |
| Stockout risk | P(lead-time demand > *IP*), normal approximation with σ from the model's interval for *L*-day totals |
| Overstock risk | P(demand over the overstock window < on hand − *SS*), same approximation |

Each position gets one status:
- **Critical**: out of stock, or stock runs out before a new order could arrive.
- **Low**: the inventory position is within the warning buffer of the reorder point.
- **Overstocked**: stock exceeds the overstock window of demand plus safety stock, or the
  maximum stock.
- **Healthy**: anything else.

Open orders count as incoming, so a position that already has an order is not recommended
twice.

## API

All endpoints are under `/api` and need a bearer token, except `POST /api/auth/login` and
`/api/health`. Inputs are validated with Pydantic, and errors return `{"detail": …}` with
these status codes:
- 400: invalid operation
- 401: not signed in
- 404: not found
- 409: conflict (for example insufficient stock, a duplicate code, or a protected delete)
- 422: invalid input

List endpoints accept `page` and `page_size`. Every request is logged with its status and
duration. The full reference is in Swagger at `/docs`.

| Area | Endpoints |
|---|---|
| Auth | `POST /auth/login`, `GET /auth/me` |
| Catalogue | `/products` (CRUD, `/{id}/profile`, `/{id}/restore`), `/categories`, `/suppliers`, `/warehouses` |
| Stock | `GET /inventory`, `POST /inventory/adjust`, `GET /stock-movements`, `GET/POST /sales` |
| Purchasing | `/purchase-orders` (CRUD, `/{id}/status`, `/{id}/receive`, `/from-recommendations`) |
| Forecasting | `/forecasts/series`, `/forecasts/backtest`, `/forecasts/top`, `/forecasts/runs`, `POST /forecasts/generate` |
| Planning | `GET /replenishment`, `GET /dashboard`, `/analytics/overview`, `/analytics/products`, `/analytics/compare`, `/analytics/insights` |
| Models | `GET /models` (`engine`, `benchmark` filters), `/models/active`, `/models/registry`, `/models/compare?suite=`, `/models/{id}`, `/models/decisions`, `POST /models/train`, `GET /models/jobs`, `/models/jobs/{id}`, `POST /models/retrain`, `POST /models/{id}/activate` |
| Engine forecasts | `GET /forecast` (`model=production\|seasonal\|trend\|product\|super`), `/forecast/seasonal`, `/forecast/trend`, `/forecast/product`, `/forecast/super`, `/forecast/compare`, `/forecast/backtest`. Each takes `product_id`, `warehouse_id` and `horizon` (7, 14, 30, 60 or 90). It returns daily points with 80/95% bands, window totals, and the model's name, version, engine, training version, data source and test error. |
| Intelligence | `GET /intelligence/seasonal`, `/intelligence/trend`, `/intelligence/product` |
| Datasets | `GET /datasets`, `/datasets/{key}`, `POST /datasets/generate`, `DELETE /datasets/{key}` (synthetic only, unused only) |
| System | `/notifications`, `/settings` |

Insights are generated by rules over computed facts, such as a demand change against last
year or a stockout before the lead time. Each insight carries those facts, and the wording
is produced by a `Narrator`. The default `TemplateNarrator` can be swapped for an LLM-backed
narrator without changing the analysis.

## Tests

| Suite | Command | Count |
|---|---|---|
| ML pipeline (cleaning, no-leakage, train/inference parity, metrics, intervals, artifacts, determinism), engines (generators, direct features, every candidate unchanged when the future is corrupted, the original model run as the suite runs it, WAPE on zero-demand days, meta-learners, chronology, selection on validation, a full suite and its artifacts) and the independent benchmark (origin nesting, simple baselines, every choice unchanged when a test window and later days are corrupted, undefined per-series WAPE, the promotion policy) | `cd ml && python -m pytest` | 49 |
| Backend API and services on a temporary database, including a fast suite trained on a dataset slice and registered (registry, comparison, every engine at every horizon, intelligence, datasets, replenishment on an engine model, stale-history warning on engines, the production forecast and replenishment, backtests with zero demand, retraining keeps an engine in production, the promotion policy on suite registration and retraining, decisions endpoint, manual activations recorded) | `cd backend && python -m pytest` | 44 |
| Frontend unit (formatting, dates, query strings) | `cd ims-frontend && npm test` | 8 |
| End-to-end browser flows: sign-in, every page at 3 widths, product and stock ledger, recommendation → PO → receipt, settings, deletes, engines (model switch, Super Model verdict, registry tabs, dataset generate and delete), retraining | `cd ims-frontend && npm run test:e2e` (add `-- --retrain` for the retraining spec) | 8 specs |

The end-to-end suite drives a real browser through the globally installed
[`playwright-cli`](https://github.com/microsoft/playwright-cli). It expects both servers
running on a freshly seeded database. It creates its own records, so re-seed afterwards for
a clean demo.

## Limitations

- **Dataset.** The Kaggle dataset is anonymous and very regular; it is widely believed to be
  synthetic. Accuracy on real retail data, with promotions, stockouts and new products, will
  be lower.
- **Partly simulated business.** Product, supplier and location metadata are simulated. The
  model covers the 500 dataset-linked product-location pairs, and retraining adds new sales
  for those pairs. Products and locations created in the app are not linked to dataset ids,
  so they are forecast with their recent daily average, with a Poisson-floored interval.
  Bringing them into the model would need a mapping to new series ids and at least 395 days
  of history.
- **Holidays.** US public holidays are used as a proxy because the dataset has no country.
- **Interval calibration.** Out of sample, the 80% band covers 75% of days and the 95% band
  92%, so the bands are a little narrow. Bands summed across many series assume their
  errors move together, which makes aggregate bands wide.
- **Promotion policy.** It compares validation WAPE on the data available at each training.
  It is a safeguard against churn, not a substitute for monitoring live accuracy. A retrained
  original model is rarely comparable with the production version, because their validation
  windows differ once the business date moves, so refreshing it is a manual activation.
- **Single tenant.** There is one demo user, no roles or permissions beyond sign-in, and a
  light theme only.
- **Stacking evidence.** On the public dataset the Super Model is 0.25 points worse on test
  than the original model in the six-window suite (worse in both test windows), and 0.23
  points worse over the 10 windows of the independent benchmark. The suite selected it on
  validation by 0.007 points over the Seasonal engine and 0.027 over the original model.
  Those validation differences are noise: their sign flips between the two validation
  windows, and a week-block bootstrap interval contains zero. The promotion policy now
  requires a 0.25-point margin, so a suite like that one would no longer replace the
  incumbent. The current production model was chosen under the old rule and has been left
  in place.
- **Selection effects.** The Super Model and each engine are the best of three candidates on
  the same validation windows they are then ranked on, which flatters them slightly against
  the original model, which has no candidates in the suite. The original model's own training
  script, in turn, chose XGBoost and set its holdout on its last two 90-day folds, which for
  the registered version are the suite's test windows.
- **Evidence base.** The suite has two test windows of 90 days; the independent benchmark
  has ten on the public data (every season at least twice) but only two per synthetic set.
  Successive windows share most of their training data, so they are not independent
  experiments. Bootstrap intervals show the sampling noise within the windows, not across
  other periods, datasets or training randomness.
- **Stale history.** Models treat days without records as zero demand. If the business date
  is moved past the end of the sales history, the engine pages, the production forecast and
  the replenishment page show a warning, because the forecasts are then meaningless.
- **Engine coverage.** Engines cover the dataset-linked products and locations only. Items
  created in the app keep the recent-average fallback.
- **Synthetic data.** The generators are plausible simulations, not calibrated to any real
  business. Their scores compare models with each other; they say nothing about absolute
  accuracy.
- **Background jobs.** Training runs in a thread inside the API process. A production
  deployment would move it to a job queue.
