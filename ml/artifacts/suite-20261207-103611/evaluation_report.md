# Four-engine evaluation: suite-20261207-103611

Benchmark: **public** · dataset: Store Item Demand Forecasting Challenge (train.csv) · 913,000 rows, 500 series, 2013-01-01 .. 2017-12-31 · 1902s

## Origins

- meta: train <= 2016-07-09, forecast 2016-07-10 .. 2016-10-07
- meta: train <= 2016-10-07, forecast 2016-10-08 .. 2017-01-05
- validation: train <= 2017-01-05, forecast 2017-01-06 .. 2017-04-05
- validation: train <= 2017-04-05, forecast 2017-04-06 .. 2017-07-04
- test: train <= 2017-07-04, forecast 2017-07-05 .. 2017-10-02
- test: train <= 2017-10-02, forecast 2017-10-03 .. 2017-12-31

## Engines: candidate comparison (validation WAPE %)

- **Seasonal Demand Intelligence**: sarimax 11.49, ets 11.10, xgboost_calendar 10.47 (selected)
- **Sales Trend Intelligence**: lightgbm 10.99, xgboost 10.93 (selected), random_forest 11.00
- **Product Demand Intelligence**: catboost 10.73 (selected), random_forest 10.79, gradient_boosting 10.82
- **Super Model meta-learners**: ridge 10.63, elasticnet 10.55, weighted_average 10.47 (selected)

## All models on identical windows

| Model | Validation WAPE % | Test WAPE % | Test sMAPE % | Test MAE | Test RMSE | Test bias % |
|---|---:|---:|---:|---:|---:|---:|
| Engine 04: Super Model **(production)** | 10.47 | 10.24 | 11.84 | 6.25 | 8.10 | +0.86 |
| Engine 01: Seasonal | 10.47 | 10.20 | 11.79 | 6.23 | 8.07 | +1.26 |
| Original model (XGBoost recursive) | 10.49 | 9.99 | 11.58 | 6.10 | 7.91 | +0.32 |
| Engine 03: Product | 10.73 | 10.08 | 11.66 | 6.16 | 8.00 | -0.58 |
| Engine 02: Trend | 10.93 | 11.58 | 13.13 | 7.07 | 9.29 | +1.99 |

Production rule: Lowest pooled validation WAPE among the original model, the three engines and the Super Model. Test metrics are reported only.

**Verdict:** The Super Model's test WAPE (10.24%) is 0.25 points higher than the best individual model (baseline, 9.99%).

## Super Model weights

- seasonal: base 0.344, change per 90 days of horizon +0.000
- trend: base 0.313, change per 90 days of horizon +0.000
- product: base 0.344, change per 90 days of horizon +0.000
