"""Weather risk heatmap over the trip corridor for hours 0..48 after departure.

A regular lat/lon grid is laid over the routes' bounding box and only cells
within the corridor half-width of any route are kept. Spacing is chosen so the
grid stays under ``MAX_POINTS`` (each point is one forecast lookup). Every
point gets a 0..1 weight per hour; the browser switches hours by changing the
heatmap layer's weight expression, so scrubbing never re-uploads data.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta
from typing import List, Sequence

import numpy as np

from . import geo
from .risk import continuous_score
from .weather import fetch_hourly

HOURS = 48
MAX_POINTS = 220
MIN_SPACING_M = 8_000
MIN_HALF_WIDTH_M = 40_000
MAX_HALF_WIDTH_M = 100_000
MAX_CANDIDATES = 40_000  # grid points tested before the corridor filter
MAX_LINE_POINTS = 3_000  # densified route vertices used for the distance test


def _densify(line: np.ndarray, step_m: float) -> np.ndarray:
    cum = geo.cumulative_distance_m(line)
    return geo.interpolate_along(line, cum, np.arange(0.0, cum[-1] + step_m, step_m))


def corridor_grid(lines: Sequence[np.ndarray], max_points: int = MAX_POINTS):
    """Grid points (lat, lon) inside the corridor, plus the spacing in meters."""
    longest = max(geo.cumulative_distance_m(line)[-1] for line in lines)
    half_width = float(np.clip(0.06 * longest, MIN_HALF_WIDTH_M, MAX_HALF_WIDTH_M))
    all_coords = np.vstack(lines)
    mean_lat = float(np.mean(all_coords[:, 0]))
    m_per_deg_lat = 111_320.0
    m_per_deg_lon = m_per_deg_lat * math.cos(math.radians(mean_lat))
    pad_lat, pad_lon = half_width / m_per_deg_lat, half_width / m_per_deg_lon
    lat_min, lon_min = all_coords.min(axis=0) - (pad_lat, pad_lon)
    lat_max, lon_max = all_coords.max(axis=0) + (pad_lat, pad_lon)

    bbox_area = ((lat_max - lat_min) * m_per_deg_lat) * ((lon_max - lon_min) * m_per_deg_lon)
    total_len = sum(geo.cumulative_distance_m(line)[-1] for line in lines)
    min_spacing = max(MIN_SPACING_M, math.sqrt(bbox_area / MAX_CANDIDATES))

    def grid_at(spacing: float) -> np.ndarray:
        step = max(spacing / 3, total_len / MAX_LINE_POINTS)
        dense = np.vstack([_densify(line, step) for line in lines])
        lats = np.arange(lat_min, lat_max, spacing / m_per_deg_lat)
        lons = np.arange(lon_min, lon_max, spacing / m_per_deg_lon)
        grid = np.array(np.meshgrid(lats, lons, indexing="ij")).reshape(2, -1).T
        return grid[geo.min_distance_to_polyline_m(grid, dense) <= half_width]

    # Point count scales with 1/spacing^2: start from the corridor-area guess
    # and rescale toward ~95% of the budget, keeping the densest grid that fits.
    longest_area = longest * 2 * half_width
    spacing = max(min_spacing, math.sqrt(longest_area / max_points))
    best = None
    for _ in range(5):
        points = grid_at(spacing)
        if len(points) <= max_points and (best is None or len(points) > len(best[0])):
            best = (points, spacing)
        if 0.85 * max_points <= len(points) <= max_points or (spacing <= min_spacing and len(points) <= max_points):
            break
        spacing = max(min_spacing, spacing * math.sqrt(len(points) / (0.95 * max_points)))
    return best if best is not None else (points[:max_points], spacing)


def build_heatmap(lines: Sequence[np.ndarray], departure: datetime, load_lbs: float) -> dict:
    points, spacing = corridor_grid(lines)
    series = fetch_hourly([tuple(p) for p in points], departure, departure + timedelta(hours=HOURS))
    start = departure.timestamp()
    weights: List[List[float]] = []
    for s in series:
        wind, rain, snow = s.hourly_grid(start, HOURS)
        score = continuous_score(wind, rain, snow, load_lbs) / 4.0
        weights.append([round(float(w), 3) for w in score])
    return {
        "start": departure.isoformat(),
        "hours": HOURS,
        "spacing_m": round(spacing),
        "points": [[round(float(lon), 4), round(float(lat), 4)] for lat, lon in points],
        "weights": weights,
    }
