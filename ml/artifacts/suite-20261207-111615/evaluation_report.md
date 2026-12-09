# Four-engine evaluation: suite-20261207-111615

Benchmark: **synthetic** · dataset: Synthetic urban inventory (seed 7) · 131,520 rows, 120 series, 2022-01-01 .. 2024-12-31 · 604s

## Origins

- meta: train <= 2023-10-08, forecast 2023-10-09 .. 2024-01-06
- validation: train <= 2024-01-06, forecast 2024-01-07 .. 2024-04-05
- validation: train <= 2024-04-05, forecast 2024-04-06 .. 2024-07-04
- test: train <= 2024-07-04, forecast 2024-07-05 .. 2024-10-02
- test: train <= 2024-10-02, forecast 2024-10-03 .. 2024-12-31

## Engines: candidate comparison (validation WAPE %)

- **Seasonal Demand Intelligence**: sarimax 50.65 (selected), ets 60.16, xgboost_calendar 52.70
- **Sales Trend Intelligence**: lightgbm 50.85, xgboost 50.91, random_forest 50.44 (selected)
- **Product Demand Intelligence**: catboost 57.56 (selected), random_forest 63.42, gradient_boosting 62.66
- **Super Model meta-learners**: ridge 50.14, elasticnet 49.83 (selected), weighted_average 49.95

## All models on identical windows

| Model | Validation WAPE % | Test WAPE % | Test sMAPE % | Test MAE | Test RMSE | Test bias % |
|---|---:|---:|---:|---:|---:|---:|
| Engine 04: Super Model **(production)** | 49.83 | 55.03 | 84.55 | 3.64 | 7.56 | +5.71 |
| Engine 02: Trend | 50.44 | 54.04 | 84.40 | 3.57 | 7.52 | +1.42 |
| Engine 01: Seasonal | 50.65 | 54.49 | 85.36 | 3.60 | 7.64 | -0.53 |
| Original model (XGBoost recursive) | 53.10 | 54.84 | 84.48 | 3.62 | 7.64 | +5.07 |
| Engine 03: Product | 57.56 | 57.68 | 85.04 | 3.81 | 8.09 | +8.33 |

Production rule: Lowest pooled validation WAPE among the original model, the three engines and the Super Model. Test metrics are reported only.

**Verdict:** The Super Model's test WAPE (55.03%) is 0.99 points higher than the best individual model (trend, 54.04%).

## Super Model weights

- seasonal: base 0.582, change per 90 days of horizon +0.000
- trend: base 0.436, change per 90 days of horizon +0.000
- product: base 0.000, change per 90 days of horizon +0.000
