# Model evaluation report — fc-20261207-083650

Trained 2026-12-07T08:37:36.211734+00:00 in 46s.

## Dataset

- Store Item Demand Forecasting Challenge (train.csv)
- Source: Kaggle competition 'demand-forecasting-kernels-only' (https://www.kaggle.com/competitions/demand-forecasting-kernels-only)
- Retrieved from: Public mirror of the competition train.csv on Hugging Face (datasets/ibnummuhammad/coal-price-data, demand-forecasting-kernels-only/train.csv)
- 913,000 records, 10 stores, 50 items, 2013-01-01 .. 2017-12-31

## Validation

Rolling-origin backtest, 2 folds x 90 days, recursive multi-step forecasts. Each fold trains only on days before its origin; XGBoost early-stops on the 56 days before the origin.

- Fold 1: train ≤ 2017-07-04, test 2017-07-05 .. 2017-10-02
- Fold 2: train ≤ 2017-10-02, test 2017-10-03 .. 2017-12-31

## Candidate comparison (pooled over folds, daily store-item level)

| Model | WAPE % | sMAPE % | MAE | RMSE | Bias % |
|---|---:|---:|---:|---:|---:|
| XGBoost gradient boosting (global, recursive) **(selected)** | 9.99 | 11.58 | 6.10 | 7.91 | +0.32 |
| Multiplicative seasonal decomposition | 10.19 | 11.78 | 6.22 | 8.05 | +1.80 |
| Seasonal naive (t-364) | 14.37 | 16.84 | 8.77 | 11.43 | -4.03 |
| Moving average (30 days) | 18.52 | 19.65 | 11.31 | 14.88 | +8.47 |

## Selected model by horizon (last fold)

| Days ahead | WAPE % | sMAPE % | MAE | RMSE |
|---|---:|---:|---:|---:|
| 1-7 | 10.50 | 12.08 | 6.04 | 7.76 |
| 8-14 | 10.43 | 11.93 | 6.02 | 7.75 |
| 15-30 | 10.29 | 11.78 | 5.91 | 7.66 |
| 31-60 | 9.93 | 11.30 | 6.11 | 7.92 |
| 61-90 | 11.80 | 13.52 | 5.28 | 6.84 |

## Prediction intervals

Empirical quantiles of relative holdout error (actual - forecast) / forecast.
Holdout coverage (in-sample for the interval fit): 80% band 80.0%, 95% band 95.0%.
Out-of-sample check (intervals fitted on earlier folds, scored on the last fold): 80% band 75.1%, 95% band 92.3%.

## Top features (gain share)

- `dayofweek`: 26.5%
- `trend_30_90`: 19.2%
- `month`: 11.4%
- `seas_ly_ahead`: 9.2%
- `is_weekend`: 8.5%
- `dow_index_52w`: 8.4%
- `week`: 5.8%
- `dayofyear`: 2.8%
- `season`: 1.9%
- `quarter`: 1.3%
- `day`: 0.8%
- `is_month_start`: 0.4%
