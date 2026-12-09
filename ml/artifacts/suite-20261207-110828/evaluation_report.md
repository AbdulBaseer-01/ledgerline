# Four-engine evaluation: suite-20261207-110828

Benchmark: **synthetic** · dataset: Synthetic retail demand (seed 42) · 263,040 rows, 240 series, 2022-01-01 .. 2024-12-31 · 463s

## Origins

- meta: train <= 2023-10-08, forecast 2023-10-09 .. 2024-01-06
- validation: train <= 2024-01-06, forecast 2024-01-07 .. 2024-04-05
- validation: train <= 2024-04-05, forecast 2024-04-06 .. 2024-07-04
- test: train <= 2024-07-04, forecast 2024-07-05 .. 2024-10-02
- test: train <= 2024-10-02, forecast 2024-10-03 .. 2024-12-31

## Engines: candidate comparison (validation WAPE %)

- **Seasonal Demand Intelligence**: sarimax 31.97 (selected), ets 34.50, xgboost_calendar 32.72
- **Sales Trend Intelligence**: lightgbm 32.66, xgboost 32.65 (selected), random_forest 33.06
- **Product Demand Intelligence**: catboost 35.55 (selected), random_forest 35.60, gradient_boosting 36.09
- **Super Model meta-learners**: ridge 31.77, elasticnet 31.75 (selected), weighted_average 32.05

## All models on identical windows

| Model | Validation WAPE % | Test WAPE % | Test sMAPE % | Test MAE | Test RMSE | Test bias % |
|---|---:|---:|---:|---:|---:|---:|
| Engine 04: Super Model **(production)** | 31.75 | 30.93 | 35.83 | 9.59 | 15.42 | -0.04 |
| Engine 01: Seasonal | 31.97 | 31.44 | 36.21 | 9.75 | 15.55 | +3.11 |
| Engine 02: Trend | 32.65 | 31.84 | 36.64 | 9.87 | 15.87 | +0.90 |
| Original model (XGBoost recursive) | 34.67 | 34.75 | 39.67 | 10.77 | 16.89 | +5.74 |
| Engine 03: Product | 35.55 | 32.86 | 37.18 | 10.19 | 16.33 | +4.66 |

Production rule: Lowest pooled validation WAPE among the original model, the three engines and the Super Model. Test metrics are reported only.

**Verdict:** The Super Model's test WAPE (30.93%) is 0.51 points lower than the best individual model (seasonal, 31.44%).

## Super Model weights

- seasonal: base 0.643, change per 90 days of horizon +0.000
- trend: base 0.290, change per 90 days of horizon +0.000
- product: base 0.039, change per 90 days of horizon +0.000
