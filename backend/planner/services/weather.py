"""Hourly forecasts from Open-Meteo, batched and cached.

Points are snapped to a 0.05 degree grid (~3.5 mi), deduplicated, and fetched
many locations per request. Forecast models resolve weather at 3-13 km, so the
snap does not lose meaningful detail while letting nearby checkpoints and
overlapping routes share one lookup. Results are cached per grid cell and UTC
date range for 30 minutes.
"""
from __future__ import annotations

import logging
import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np
import requests
from django.conf import settings
from django.core.cache import cache

from .risk import Conditions

logger = logging.getLogger(__name__)

LatLon = Tuple[float, float]

GRID_DEG = 0.05
BATCH_SIZE = 100
MAX_WORKERS = 4
CACHE_TTL_S = 30 * 60
REQUEST_TIMEOUT_S = 30
FORECAST_HORIZON_DAYS = 15
HOURLY_VARS = ("wind_speed_10m", "wind_gusts_10m", "rain", "showers", "snowfall", "temperature_2m", "weather_code")


class WeatherError(Exception):
    pass


@dataclass
class HourlySeries:
    """Hourly values for one location. ``times`` are UTC epoch seconds.

    Precipitation values at time T are the accumulation over the hour ending
    at T (Open-Meteo convention), i.e. already a rate in in/hr.
    """

    times: np.ndarray
    wind_mph: np.ndarray
    gust_mph: np.ndarray
    rain_in: np.ndarray  # rain + convective showers
    snow_in: np.ndarray
    temp_f: np.ndarray
    code: np.ndarray

    @classmethod
    def from_payload(cls, payload: dict) -> "HourlySeries":
        def arr(key):
            return np.array([np.nan if v is None else v for v in payload[key]], dtype=float)

        return cls(
            times=np.array(payload["time"], dtype=float),
            wind_mph=arr("wind_speed_10m"),
            gust_mph=arr("wind_gusts_10m"),
            rain_in=np.nan_to_num(arr("rain")) + np.nan_to_num(arr("showers")),
            snow_in=np.nan_to_num(arr("snowfall")),
            temp_f=arr("temperature_2m"),
            code=arr("weather_code"),
        )

    def _bucket(self, t: float) -> int:
        """Index of the hourly accumulation period that contains time t."""
        idx = math.ceil((t - self.times[0]) / 3600.0)
        return int(min(max(idx, 0), len(self.times) - 1))

    def conditions_at(self, t: float) -> Conditions:
        b = self._bucket(t)
        return Conditions(
            wind_mph=float(np.nan_to_num(np.interp(t, self.times, self.wind_mph))),
            gust_mph=_opt(np.interp(t, self.times, self.gust_mph)),
            rain_in_hr=float(self.rain_in[b]),
            snow_in_hr=float(self.snow_in[b]),
            temperature_f=_opt(np.interp(t, self.times, self.temp_f)),
            weather_code=None if np.isnan(self.code[b]) else int(self.code[b]),
        )

    def hourly_grid(self, start_epoch: float, hours: int) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Wind, rain and snow at start + 0..hours (inclusive), hourly."""
        ts = start_epoch + 3600.0 * np.arange(hours + 1)
        idx = np.clip(np.ceil((ts - self.times[0]) / 3600.0).astype(int), 0, len(self.times) - 1)
        wind = np.nan_to_num(np.interp(ts, self.times, self.wind_mph))
        return wind, self.rain_in[idx], self.snow_in[idx]


def _opt(value) -> Optional[float]:
    value = float(value)
    return None if math.isnan(value) else round(value, 1)


def _snap(lat: float, lon: float) -> LatLon:
    return (round(round(lat / GRID_DEG) * GRID_DEG, 4), round(round(lon / GRID_DEG) * GRID_DEG, 4))


def _cache_key(cell: LatLon, start_date: str, end_date: str) -> str:
    return f"wx:v1:{cell[0]}:{cell[1]}:{start_date}:{end_date}"


def _redact(text: str) -> str:
    """Keep the API key (sent as a query parameter) out of logs."""
    key = settings.OPEN_METEO_API_KEY
    return text.replace(key, "***") if key else text


def _fetch_batch(cells: Sequence[LatLon], start_date: str, end_date: str) -> List[dict]:
    params = {
        "latitude": ",".join(f"{c[0]:.4f}" for c in cells),
        "longitude": ",".join(f"{c[1]:.4f}" for c in cells),
        "hourly": ",".join(HOURLY_VARS),
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "temperature_unit": "fahrenheit",
        "timezone": "GMT",
        "timeformat": "unixtime",
        "start_date": start_date,
        "end_date": end_date,
    }
    if settings.OPEN_METEO_API_KEY:
        params["apikey"] = settings.OPEN_METEO_API_KEY
    headers = {"User-Agent": settings.HTTP_USER_AGENT}
    try:
        resp = requests.get(settings.OPEN_METEO_URL, params=params, headers=headers, timeout=REQUEST_TIMEOUT_S)
    except requests.RequestException as exc:
        logger.warning("Weather request failed: %s", _redact(str(exc)))
        raise WeatherError("Weather service is unreachable; please retry shortly.") from None
    if resp.status_code == 429:
        raise WeatherError("Weather service rate limit reached; please retry in a minute.")
    if resp.status_code != 200:
        logger.warning("Weather service returned %s: %s", resp.status_code, _redact(resp.text[:200]))
        raise WeatherError("Weather service returned an error; please retry shortly.")
    data = resp.json()
    results = data if isinstance(data, list) else [data]
    return [r["hourly"] for r in results]


def fetch_hourly(points: Sequence[LatLon], start: datetime, end: datetime) -> List[HourlySeries]:
    """Hourly series for each point covering [start, end] (UTC datetimes)."""
    if not points:
        return []
    start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    now = datetime.now(timezone.utc)
    if end_utc > now + timedelta(days=FORECAST_HORIZON_DAYS):
        raise WeatherError("Trip extends beyond the 15-day forecast horizon.")
    # One extra hour on each side so interpolation never runs off the ends.
    start_date = (start_utc - timedelta(hours=1)).date().isoformat()
    end_date = (end_utc + timedelta(hours=2)).date().isoformat()

    cells = [_snap(lat, lon) for lat, lon in points]
    unique = list(dict.fromkeys(cells))
    keys = {cell: _cache_key(cell, start_date, end_date) for cell in unique}
    cached = cache.get_many(list(keys.values()))
    payloads: Dict[LatLon, dict] = {cell: cached[k] for cell, k in keys.items() if k in cached}

    missing = [cell for cell in unique if cell not in payloads]
    if missing:
        batches = [missing[i : i + BATCH_SIZE] for i in range(0, len(missing), BATCH_SIZE)]
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as pool:
            results = list(pool.map(lambda b: _fetch_batch(b, start_date, end_date), batches))
        fresh = {}
        for batch, hourly_list in zip(batches, results):
            for cell, hourly in zip(batch, hourly_list):
                payloads[cell] = hourly
                fresh[keys[cell]] = hourly
        cache.set_many(fresh, CACHE_TTL_S)
        logger.info("Weather: %d cells (%d cached, %d fetched)", len(unique), len(unique) - len(missing), len(missing))

    series = {cell: HourlySeries.from_payload(payloads[cell]) for cell in unique}
    return [series[cell] for cell in cells]
