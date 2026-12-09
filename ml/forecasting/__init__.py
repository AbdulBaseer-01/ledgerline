"""Demand forecasting engine.

This package is independent of the API and the frontend. It knows nothing about
the database: it takes a long-format sales table (date, store, item, sales),
turns it into a dense panel, trains and evaluates models, and produces
forecasts with empirical uncertainty intervals.
"""

from .panel import Panel, build_panel
from .inference import load_forecaster, Forecaster

__all__ = ["Panel", "build_panel", "load_forecaster", "Forecaster"]
