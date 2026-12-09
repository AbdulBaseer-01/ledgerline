"""The four-engine forecasting architecture.

    Engine 01  Seasonal Demand Intelligence   SARIMAX | exponential smoothing | XGBoost on calendar features
    Engine 02  Sales Trend Intelligence       LightGBM | XGBoost | random forest on momentum features
    Engine 03  Product Demand Intelligence    CatBoost | random forest | gradient boosting on product features
    Engine 04  Super Model                    ridge | ElasticNet | weighted average over the three engines

Every engine forecasts the same target (daily units per location and product)
for days 1..90 after the origin, so their outputs line up and can be stacked.
``suite.run_suite`` trains and evaluates all of them with chronological
separation; ``forecasting.inference.load_forecaster`` loads any of them.
"""

from .models import ENGINES
from .super import ENGINE_ORDER, META_LEARNERS

__all__ = ["ENGINES", "ENGINE_ORDER", "META_LEARNERS"]
