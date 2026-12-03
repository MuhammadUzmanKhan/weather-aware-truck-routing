"""Route options from third-party routing engines.

Primary: Valhalla with ``truck`` costing (truck speeds, restrictions, weight).
Fallback: OSRM car profile with a truck speed cap.

Engines often return fewer than three alternatives (especially for short
trips), so each provider also supplies detour candidates (see
``valhalla_detours`` / ``osrm_detours``); candidates that mostly duplicate an
existing option or are far slower than the fastest are dropped.
"""
from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterator, List, Optional, Sequence, Tuple

import numpy as np
import requests
from django.conf import settings

from . import geo

logger = logging.getLogger(__name__)

LatLon = Tuple[float, float]
Thunk = Callable[[], "Route"]

ROUTE_OPTIONS = 3
REQUEST_TIMEOUT_S = 25
TRUCK_TARE_LBS = 35_000  # typical tractor + trailer empty weight
LBS_PER_TONNE = 2204.62
OSRM_TRUCK_MAX_MPS = 65 * geo.METERS_PER_MILE / 3600  # 65 mph cap for car-profile fallback
DUPLICATE_OVERLAP = 0.85  # share of a candidate lying on an existing route
DETOUR_MAX_SLOWDOWN = 1.6  # discard detours this much slower than the fastest route


class RoutingError(Exception):
    """Raised when no route can be produced."""


PROVIDER_ERRORS = (RoutingError, requests.RequestException, KeyError, ValueError, IndexError)


@dataclass
class Route:
    coords: np.ndarray  # (N, 2) lat/lon
    cum_dist_m: np.ndarray  # (N,)
    cum_time_s: np.ndarray  # (N,) seconds from departure
    summary: str
    provider: str

    @property
    def distance_m(self) -> float:
        return float(self.cum_dist_m[-1])

    @property
    def duration_s(self) -> float:
        return float(self.cum_time_s[-1])

    def time_at(self, distance_m) -> np.ndarray:
        return np.interp(distance_m, self.cum_dist_m, self.cum_time_s)


def _session() -> requests.Session:
    session = requests.Session()
    session.headers["User-Agent"] = settings.HTTP_USER_AGENT
    return session


def _summary_from_names(weighted_names: Counter) -> str:
    names = [name for name, _ in weighted_names.most_common(3) if name]
    return " / ".join(names[:2]) if names else "Local roads"


# Valhalla --------------------------------------------------------------------

def _valhalla_trip_to_route(trip: dict) -> Route:
    coords_parts, time_parts = [], []
    road_lengths: Counter = Counter()
    for leg in trip["legs"]:
        shape = geo.decode_polyline(leg["shape"], precision=6)
        cum_d = geo.cumulative_distance_m(shape)
        times = np.zeros(len(shape))
        for m in leg.get("maneuvers", []):
            begin, end = m["begin_shape_index"], m["end_shape_index"]
            span = cum_d[end] - cum_d[begin]
            if end > begin and span > 0:
                frac = (cum_d[begin : end + 1] - cum_d[begin]) / span
                times[begin : end + 1] = times[begin] + frac * m["time"]
            elif end > begin:
                times[begin : end + 1] = times[begin]
            for name in m.get("street_names", [])[:1]:
                road_lengths[name] += m.get("length", 0)
        offset = time_parts[-1][-1] if time_parts else 0.0
        if coords_parts:  # consecutive legs share their joining vertex
            shape, times = shape[1:], times[1:]
        coords_parts.append(shape)
        time_parts.append(times + offset)
    coords = np.vstack(coords_parts)
    cum_time = np.concatenate(time_parts)
    cum_time = np.maximum.accumulate(cum_time)  # guard against rounding dips
    return Route(coords, geo.cumulative_distance_m(coords), cum_time, _summary_from_names(road_lengths), "valhalla")


def valhalla_routes(
    waypoints: Sequence[LatLon], load_lbs: float, alternates: int, exclude_polygons: Optional[list] = None
) -> List[Route]:
    locations = [{"lat": lat, "lon": lon} for lat, lon in waypoints]
    gross_tonnes = (TRUCK_TARE_LBS + load_lbs) / LBS_PER_TONNE
    body = {
        "locations": locations,
        "costing": "truck",
        "costing_options": {"truck": {"weight": round(gross_tonnes, 1)}},
        "units": "kilometers",
        "directions_type": "maneuvers",
        "alternates": alternates,
    }
    if exclude_polygons:
        body["exclude_polygons"] = exclude_polygons
    resp = _session().post(settings.VALHALLA_URL, json=body, timeout=REQUEST_TIMEOUT_S)
    if resp.status_code != 200:
        raise RoutingError(f"Valhalla {resp.status_code}: {resp.text[:200]}")
    data = resp.json()
    trips = [data["trip"]] + [alt["trip"] for alt in data.get("alternates", [])]
    return [_valhalla_trip_to_route(trip) for trip in trips]


def _square(lat: float, lon: float, half_side_m: float) -> list:
    dlat = half_side_m / 111_320.0
    dlon = dlat / np.cos(np.radians(lat))
    return [[lon - dlon, lat - dlat], [lon + dlon, lat - dlat], [lon + dlon, lat + dlat], [lon - dlon, lat + dlat], [lon - dlon, lat - dlat]]


def valhalla_detours(origin: LatLon, destination: LatLon, fastest: Route, load_lbs: float) -> Iterator[Thunk]:
    """Re-route with a small patch of the fastest route blocked.

    Blocking a ~1.4 km square (the public server caps polygon perimeter at
    10 km) makes the engine pick the best road that avoids it, which yields
    realistic alternatives rather than forced detours.
    """
    for fraction in (0.5, 0.3, 0.7):
        lat, lon = geo.interpolate_along(fastest.coords, fastest.cum_dist_m, [fastest.distance_m * fraction])[0]
        square = _square(lat, lon, 700)
        yield lambda square=square: valhalla_routes([origin, destination], load_lbs, 0, [square])[0]


# OSRM ------------------------------------------------------------------------

def _osrm_route_to_route(route: dict) -> Route:
    coords = np.array([(lat, lon) for lon, lat in route["geometry"]["coordinates"]], dtype=float)
    seg_dist, seg_time = [], []
    for leg in route["legs"]:
        ann = leg["annotation"]
        seg_dist.extend(ann["distance"])
        seg_time.extend(ann["duration"])
    seg_dist = np.array(seg_dist)
    seg_time = np.array(seg_time)
    # Trucks are slower than the car profile on fast roads.
    seg_time = np.maximum(seg_time, seg_dist / OSRM_TRUCK_MAX_MPS)
    n = min(len(coords) - 1, len(seg_time))
    coords = coords[: n + 1]
    cum_time = np.concatenate([[0.0], np.cumsum(seg_time[:n])])
    summary = " / ".join(filter(None, (leg.get("summary") for leg in route["legs"]))) or "Local roads"
    return Route(coords, geo.cumulative_distance_m(coords), cum_time, summary, "osrm")


def osrm_routes(waypoints: Sequence[LatLon], load_lbs: float, alternates: int) -> List[Route]:
    del load_lbs  # the public OSRM car profile has no vehicle weight support
    path = ";".join(f"{lon:.6f},{lat:.6f}" for lat, lon in waypoints)
    params = {
        "alternatives": str(alternates) if alternates else "false",
        "overview": "full",
        "geometries": "geojson",
        "annotations": "distance,duration",
        "steps": "false",
    }
    resp = _session().get(f"{settings.OSRM_URL}/route/v1/driving/{path}", params=params, timeout=REQUEST_TIMEOUT_S)
    data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
    if resp.status_code != 200 or data.get("code") != "Ok":
        raise RoutingError(f"OSRM {resp.status_code}: {data.get('message', resp.text[:200])}")
    return [_osrm_route_to_route(r) for r in data["routes"]]


def osrm_detours(origin: LatLon, destination: LatLon, fastest: Route, load_lbs: float) -> Iterator[Thunk]:
    """Force alternatives through via points beside the straight-line midpoint."""
    del fastest
    straight_m = float(geo.haversine_m(*origin, *destination))
    bearing = geo.initial_bearing_rad(*origin, *destination)
    mid = geo.interpolate_along(np.array([origin, destination]), np.array([0.0, straight_m]), [straight_m / 2])[0]
    for share in (0.1, 0.2):
        for side in (1, -1):
            via = geo.offset_point(mid[0], mid[1], bearing + side * np.pi / 2, straight_m * share)
            yield lambda via=via: osrm_routes([origin, via, destination], load_lbs, 0)[0]


@dataclass(frozen=True)
class Provider:
    name: str
    routes: Callable[..., List[Route]]
    detours: Callable[[LatLon, LatLon, Route, float], Iterator[Thunk]]


PROVIDERS = (
    Provider("valhalla", valhalla_routes, valhalla_detours),
    Provider("osrm", osrm_routes, osrm_detours),
)


# Selection -------------------------------------------------------------------

def _overlap_fraction(candidate: Route, existing: Route, tolerance_m: float = 300.0) -> float:
    """Share of the candidate's length that runs along ``existing``."""
    sample_d = np.linspace(0, candidate.distance_m, 80)
    pts = geo.interpolate_along(candidate.coords, candidate.cum_dist_m, sample_d)
    step = max(50.0, existing.distance_m / 4000)
    dense = geo.interpolate_along(existing.coords, existing.cum_dist_m, np.arange(0, existing.distance_m, step))
    return float(np.mean(geo.min_distance_to_polyline_m(pts, dense) < tolerance_m))


def _is_distinct(candidate: Route, routes: List[Route]) -> bool:
    return all(_overlap_fraction(candidate, r) < DUPLICATE_OVERLAP for r in routes)


def get_route_options(origin: LatLon, destination: LatLon, load_lbs: float) -> List[Route]:
    """Return up to three distinct route options, fastest first."""
    errors = []
    for provider in PROVIDERS:
        try:
            routes = provider.routes([origin, destination], load_lbs, ROUTE_OPTIONS - 1)
        except PROVIDER_ERRORS as exc:
            logger.warning("Routing provider %s failed: %s", provider.name, exc)
            errors.append(f"{provider.name}: {exc}")
            continue

        distinct: List[Route] = []
        for route in routes:
            if _is_distinct(route, distinct):
                distinct.append(route)
        fastest = min(distinct, key=lambda r: r.duration_s)
        for build in provider.detours(origin, destination, fastest, load_lbs):
            if len(distinct) >= ROUTE_OPTIONS:
                break
            try:
                candidate = build()
            except PROVIDER_ERRORS as exc:
                logger.info("%s detour failed: %s", provider.name, exc)
                continue
            if candidate.duration_s <= fastest.duration_s * DETOUR_MAX_SLOWDOWN and _is_distinct(candidate, distinct):
                distinct.append(candidate)
        return sorted(distinct, key=lambda r: r.duration_s)[:ROUTE_OPTIONS]

    raise RoutingError("No routing provider could build a route. " + "; ".join(errors))


def display_indices(route: Route, tolerance_deg: float = 0.0004) -> np.ndarray:
    """Indices of the vertices to send to the browser (simplified line, ~40 m)."""
    return geo.simplify_indices(route.coords, tolerance_deg)
