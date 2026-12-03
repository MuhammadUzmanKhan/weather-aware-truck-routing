"""Small geodesy helpers. Coordinates are (lat, lon) in degrees unless noted."""
from __future__ import annotations

import numpy as np

EARTH_RADIUS_M = 6_371_008.8
METERS_PER_MILE = 1609.344


def haversine_m(lat1, lon1, lat2, lon2):
    """Great-circle distance in meters. Works on scalars or numpy arrays."""
    lat1, lon1, lat2, lon2 = (np.radians(v) for v in (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_M * np.arcsin(np.sqrt(np.clip(a, 0.0, 1.0)))


def cumulative_distance_m(coords: np.ndarray) -> np.ndarray:
    """Cumulative distance along an (N, 2) lat/lon polyline, starting at 0."""
    if len(coords) == 0:
        return np.zeros(0)
    steps = haversine_m(coords[:-1, 0], coords[:-1, 1], coords[1:, 0], coords[1:, 1])
    return np.concatenate([[0.0], np.cumsum(steps)])


def interpolate_along(coords: np.ndarray, cum_dist: np.ndarray, distances) -> np.ndarray:
    """Points located at the given distances (meters) along the polyline."""
    distances = np.clip(np.asarray(distances, dtype=float), 0.0, cum_dist[-1])
    lat = np.interp(distances, cum_dist, coords[:, 0])
    lon = np.interp(distances, cum_dist, coords[:, 1])
    return np.column_stack([lat, lon])


def decode_polyline(encoded: str, precision: int = 6) -> np.ndarray:
    """Decode a Google-style encoded polyline (Valhalla uses precision 6)."""
    factor = 10 ** precision
    coords, index, lat, lon = [], 0, 0, 0
    length = len(encoded)
    while index < length:
        deltas = []
        for _ in range(2):
            shift, result = 0, 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lon += deltas[1]
        coords.append((lat / factor, lon / factor))
    return np.array(coords, dtype=float)


def simplify_indices(coords: np.ndarray, tolerance_deg: float) -> np.ndarray:
    """Ramer-Douglas-Peucker simplification; returns the indices to keep.

    Works in planar degree space, which is accurate enough for a display
    tolerance of a few tens of meters. Iterative to avoid recursion limits on
    routes with tens of thousands of vertices.
    """
    n = len(coords)
    if n < 3:
        return np.arange(n)
    keep = np.zeros(n, dtype=bool)
    keep[0] = keep[-1] = True
    stack = [(0, n - 1)]
    while stack:
        start, end = stack.pop()
        if end - start < 2:
            continue
        a, b = coords[start], coords[end]
        segment = coords[start + 1 : end]
        ab = b - a
        norm = np.hypot(ab[0], ab[1])
        if norm == 0:
            dist = np.hypot(segment[:, 0] - a[0], segment[:, 1] - a[1])
        else:
            dist = np.abs(ab[0] * (segment[:, 1] - a[1]) - ab[1] * (segment[:, 0] - a[0])) / norm
        idx = int(np.argmax(dist))
        if dist[idx] > tolerance_deg:
            split = start + 1 + idx
            keep[split] = True
            stack.append((start, split))
            stack.append((split, end))
    return np.flatnonzero(keep)


def offset_point(lat: float, lon: float, bearing_rad: float, distance_m: float) -> tuple[float, float]:
    """Destination point given a start, an initial bearing and a distance."""
    lat1, lon1 = np.radians(lat), np.radians(lon)
    d = distance_m / EARTH_RADIUS_M
    lat2 = np.arcsin(np.sin(lat1) * np.cos(d) + np.cos(lat1) * np.sin(d) * np.cos(bearing_rad))
    lon2 = lon1 + np.arctan2(
        np.sin(bearing_rad) * np.sin(d) * np.cos(lat1), np.cos(d) - np.sin(lat1) * np.sin(lat2)
    )
    return float(np.degrees(lat2)), float(np.degrees(lon2))


def initial_bearing_rad(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    lat1, lon1, lat2, lon2 = (np.radians(v) for v in (lat1, lon1, lat2, lon2))
    y = np.sin(lon2 - lon1) * np.cos(lat2)
    x = np.cos(lat1) * np.sin(lat2) - np.sin(lat1) * np.cos(lat2) * np.cos(lon2 - lon1)
    return float(np.arctan2(y, x))


def min_distance_to_polyline_m(points: np.ndarray, line: np.ndarray) -> np.ndarray:
    """Approximate distance from each point to the nearest vertex of a dense line.

    Uses an equirectangular projection, which is accurate to well under 1% at
    the corridor scales used here (< 200 km). ``line`` should be densified so
    vertex spacing is small relative to the distances of interest.
    """
    mean_lat = np.radians(np.mean(line[:, 0]))
    kx = np.cos(mean_lat) * np.pi / 180 * EARTH_RADIUS_M
    ky = np.pi / 180 * EARTH_RADIUS_M
    out = np.empty(len(points))
    chunk = max(1, 2_000_000 // max(1, len(line)))  # bound the temporary matrix to ~16 MB
    for start in range(0, len(points), chunk):
        p = points[start : start + chunk]
        dx = (p[:, None, 1] - line[None, :, 1]) * kx
        dy = (p[:, None, 0] - line[None, :, 0]) * ky
        out[start : start + chunk] = np.sqrt(dx * dx + dy * dy).min(axis=1)
    return out
