# Four-engine evaluation: suite-20261207-135234

Benchmark: **synthetic** · dataset: Synthetic urban inventory (seed 123) · 13,152 rows, 12 series, 2022-01-01 .. 2024-12-31 · 52s

## Origins

- meta: train <= 2023-10-08, forecast 2023-10-09 .. 2024-01-06
- validation: train <= 2024-01-06, forecast 2024-01-07 .. 2024-04-05
- validation: train <= 2024-04-05, forecast 2024-04-06 .. 2024-07-04
- test: train <= 2024-07-04, forecast 2024-07-05 .. 2024-10-02
- test: train <= 2024-10-02, forecast 2024-10-03 .. 2024-12-31

## Engines: candidate comparison (validation WAPE %)

- **Seasonal Demand Intelligence**: sarimax 59.20 (selected), ets 75.21, xgboost_calendar 67.77
- **Sales Trend Intelligence**: lightgbm 65.77, xgboost 67.60, random_forest 65.59 (selected)
- **Product Demand Intelligence**: catboost 76.00, random_forest 72.30 (selected), gradient_boosting 76.14
- **Super Model meta-learners**: ridge 58.78, elasticnet 58.41 (selected), weighted_average 63.32

## All models on identical windows

| Model | Validation WAPE % | Test WAPE % | Test sMAPE % | Test MAE | Test RMSE | Test bias % |
|---|---:|---:|---:|---:|---:|---:|
| Engine 04: Super Model **(production)** | 58.41 | 57.08 | 83.89 | 3.73 | 7.41 | +8.45 |
| Engine 01: Seasonal | 59.20 | 57.39 | 84.16 | 3.75 | 7.36 | +11.82 |
| Original model (XGBoost recursive) | 61.00 | 63.42 | 84.51 | 4.14 | 7.64 | +14.27 |
| Engine 02: Trend | 65.59 | 66.71 | 87.70 | 4.36 | 8.02 | +10.90 |
| Engine 03: Product | 72.30 | 67.80 | 87.22 | 4.43 | 8.31 | +8.38 |

Production rule: Lowest pooled validation WAPE among the original model, the three engines and the Super Model. Test metrics are reported only.

**Verdict:** The Super Model's test WAPE (57.08%) is 0.32 points lower than the best individual model (seasonal, 57.39%).

## Super Model weights

- seasonal: base 0.911, change per 90 days of horizon +0.000
- trend: base 0.000, change per 90 days of horizon +0.000
- product: base 0.000, change per 90 days of horizon +0.000
