"""Synthetic routes and forecasts for tests (no network)."""
from __future__ import annotations

from typing import Callable

import numpy as np

from planner.services import geo
from planner.services.routing import Route
from planner.services.weather import HourlySeries

HOUR = 3600.0


def straight_route(lat: float = 40.0, length_miles: float = 100.0, mph: float = 50.0, summary: str = "I 80") -> Route:
    """An east-west route at constant speed."""
    length_m = length_miles * geo.METERS_PER_MILE
    deg = length_m / (111_320.0 * np.cos(np.radians(lat)))
    coords = np.column_stack([np.full(200, lat), np.linspace(-100.0, -100.0 + deg, 200)])
    cum = geo.cumulative_distance_m(coords)
    return Route(coords, cum, cum / (mph * geo.METERS_PER_MILE / HOUR), summary, "test")


def series(start_epoch: float, hours: int = 72, wind=10.0, rain=0.0, snow=0.0) -> HourlySeries:
    """Hourly series; wind/rain/snow may be constants or functions of hour index."""

    def values(spec) -> np.ndarray:
        return np.array([spec(h) if callable(spec) else spec for h in range(hours)], dtype=float)

    times = start_epoch + HOUR * np.arange(hours)
    return HourlySeries(
        times=times,
        wind_mph=values(wind),
        gust_mph=values(wind) * 1.3,
        rain_in=values(rain),
        snow_in=values(snow),
        temp_f=np.full(hours, 50.0),
        code=np.zeros(hours),
    )


def fake_fetch(by_point: Callable[[float, float], HourlySeries]):
    """Replacement for weather.fetch_hourly that builds series per (lat, lon)."""

    def fetch(points, start, end):
        return [by_point(lat, lon) for lat, lon in points]

    return fetch
