"""Build route options, sample weather at checkpoint ETAs, score and rank them."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Dict, List, Sequence, Tuple

import numpy as np
from django.core.cache import cache

from . import geo
from .risk import Assessment, Conditions, RiskLevel, assess
from .routing import Route, display_indices, get_route_options
from .weather import fetch_hourly

LatLon = Tuple[float, float]
ROUTE_IDS = "ABC"
ROUTE_CACHE_TTL_S = 30 * 60


@dataclass
class Checkpoint:
    distance_m: float
    lat: float
    lon: float
    eta: float  # UTC epoch seconds
    covers: Tuple[float, float]  # route span (m) this checkpoint represents
    conditions: Conditions
    assessment: Assessment

    @property
    def covered_m(self) -> float:
        return self.covers[1] - self.covers[0]


@dataclass
class RouteStats:
    miles_by_level: Dict[str, float]
    avg_risk: float
    max_level: RiskLevel

    @property
    def ranking_key(self) -> tuple:
        m = self.miles_by_level
        # No Travel is stricter than Severe, so it is compared first; then the
        # spec's order: Severe miles, High miles, average risk (travel time is
        # appended by the caller).
        return (m["no_travel"], m["severe"], m["high"], round(self.avg_risk, 2))


@dataclass
class AnalyzedRoute:
    id: str
    route: Route
    checkpoints: List[Checkpoint]
    stats: RouteStats

    @property
    def ranking_key(self) -> tuple:
        return self.stats.ranking_key + (round(self.route.duration_s),)


# Checkpoint sampling ----------------------------------------------------------

def checkpoint_distances(total_m: float, interval_m: float) -> np.ndarray:
    """Distances of checkpoints: the origin, every ``interval_m``, and the destination."""
    distances = np.arange(0.0, total_m, interval_m)
    if total_m - distances[-1] > 1.0:
        distances = np.append(distances, total_m)
    return distances


def coverage_spans(distances: np.ndarray) -> List[Tuple[float, float]]:
    """Each checkpoint represents the stretch of road closer to it than to its neighbours."""
    mids = (distances[:-1] + distances[1:]) / 2
    starts = np.concatenate([[distances[0]], mids])
    ends = np.concatenate([mids, [distances[-1]]])
    return list(zip(starts.tolist(), ends.tolist()))


def compute_stats(checkpoints: Sequence[Checkpoint], total_m: float) -> RouteStats:
    miles = {level.key: 0.0 for level in RiskLevel}
    weighted = 0.0
    for cp in checkpoints:
        miles[cp.assessment.level.key] += cp.covered_m / geo.METERS_PER_MILE
        weighted += int(cp.assessment.level) * cp.covered_m
    return RouteStats(
        miles_by_level={k: round(v, 1) for k, v in miles.items()},
        avg_risk=weighted / total_m if total_m else 0.0,
        max_level=max((cp.assessment.level for cp in checkpoints), default=RiskLevel.LOW),
    )


# Orchestration --------------------------------------------------------------

def plan_routes(
    origin: LatLon, destination: LatLon, departure: datetime, load_lbs: float, interval_miles: float
) -> List[AnalyzedRoute]:
    # Routing does not depend on departure time or sampling interval, so cache it:
    # changing those inputs only re-runs the (cached) weather step.
    key = "routes:v1:{:.4f},{:.4f}:{:.4f},{:.4f}:{}".format(*origin, *destination, int(load_lbs // 1000))
    routes = cache.get(key)
    if routes is None:
        routes = get_route_options(origin, destination, load_lbs)
        cache.set(key, routes, ROUTE_CACHE_TTL_S)
    return analyze_routes(routes, departure, load_lbs, interval_miles)


def analyze_routes(
    routes: Sequence[Route], departure: datetime, load_lbs: float, interval_miles: float
) -> List[AnalyzedRoute]:
    departure_epoch = departure.timestamp()
    interval_m = interval_miles * geo.METERS_PER_MILE

    samples = []  # (distances, points, etas) per route
    for route in routes:
        d = checkpoint_distances(route.distance_m, interval_m)
        samples.append((d, geo.interpolate_along(route.coords, route.cum_dist_m, d), departure_epoch + route.time_at(d)))

    # One batched weather lookup for every checkpoint on every route.
    all_points = [tuple(p) for _, pts, _ in samples for p in pts]
    latest_eta = max(float(etas[-1]) for _, _, etas in samples)
    series = iter(fetch_hourly(all_points, departure, datetime.fromtimestamp(latest_eta, timezone.utc)))

    analyzed = []
    for route_id, route, (dists, pts, etas) in zip(ROUTE_IDS, routes, samples):
        checkpoints = []
        for dist, (lat, lon), eta, span in zip(dists, pts, etas, coverage_spans(dists)):
            conditions = next(series).conditions_at(float(eta))
            checkpoints.append(
                Checkpoint(float(dist), float(lat), float(lon), float(eta), span, conditions, assess(conditions, load_lbs))
            )
        analyzed.append(AnalyzedRoute(route_id, route, checkpoints, compute_stats(checkpoints, route.distance_m)))
    return analyzed


def recommend(routes: Sequence[AnalyzedRoute]) -> AnalyzedRoute:
    return min(routes, key=lambda r: r.ranking_key)


def explain(best: AnalyzedRoute, routes: Sequence[AnalyzedRoute]) -> List[str]:
    """One sentence per alternative saying which criterion decided against it."""
    reasons = []
    criteria = (
        ("no_travel", "No Travel miles"),
        ("severe", "Severe miles"),
        ("high", "High miles"),
    )
    for other in routes:
        if other is best:
            continue
        name, mb, mo = f"Route {other.id}", best.stats.miles_by_level, other.stats.miles_by_level
        for key, label in criteria:
            if mo[key] != mb[key]:
                reasons.append(f"{name} has more {label} ({mo[key]:.0f} vs {mb[key]:.0f}).")
                break
        else:
            avg_b, avg_o = round(best.stats.avg_risk, 2), round(other.stats.avg_risk, 2)
            if avg_o != avg_b:
                reasons.append(f"{name} has higher average risk ({avg_o:.2f} vs {avg_b:.2f}).")
            else:
                delta_min = (other.route.duration_s - best.route.duration_s) / 60
                reasons.append(f"{name} has equal weather risk but is {delta_min:.0f} min slower.")
    return reasons


def advisories(best: AnalyzedRoute) -> List[str]:
    notes = []
    if best.stats.miles_by_level["no_travel"] > 0:
        notes.append("Every option crosses No Travel conditions. Consider delaying departure; use the forecast slider to find a window.")
    elif best.stats.miles_by_level["severe"] > 0:
        notes.append("Every option includes Severe weather. Drive with extra caution or adjust departure time.")
    return notes


# Serialisation ---------------------------------------------------------------

def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).isoformat().replace("+00:00", "Z")


def _round_coords(coords: np.ndarray) -> list:
    return [[round(float(lon), 5), round(float(lat), 5)] for lat, lon in coords]


def risk_segments(route: Route, checkpoints: Sequence[Checkpoint], idx: np.ndarray) -> List[dict]:
    """Display line split into runs of equal risk level, for colouring the map."""
    disp_coords, disp_dist = route.coords[idx], route.cum_dist_m[idx]
    runs: List[Tuple[int, float, float]] = []
    for cp in checkpoints:
        level = int(cp.assessment.level)
        if runs and runs[-1][0] == level:
            runs[-1] = (level, runs[-1][1], cp.covers[1])
        else:
            runs.append((level, cp.covers[0], cp.covers[1]))
    segments = []
    for level, start, end in runs:
        inner = (disp_dist > start) & (disp_dist < end)
        ends = geo.interpolate_along(route.coords, route.cum_dist_m, [start, end])
        pts = np.vstack([ends[:1], disp_coords[inner], ends[1:]])
        segments.append({"level": level, "coordinates": _round_coords(pts)})
    return segments


def serialize_route(item: AnalyzedRoute, departure: datetime, recommended_id: str) -> dict:
    route, departure_epoch = item.route, departure.timestamp()
    idx = display_indices(route)
    return {
        "id": item.id,
        "name": f"Route {item.id}",
        "summary": route.summary,
        "provider": route.provider,
        "recommended": item.id == recommended_id,
        "distance_mi": round(route.distance_m / geo.METERS_PER_MILE, 1),
        "duration_s": round(route.duration_s),
        "departure": _iso(departure_epoch),
        "arrival": _iso(departure_epoch + route.duration_s),
        "geometry": _round_coords(route.coords[idx]),
        "times_s": [round(float(t)) for t in route.cum_time_s[idx]],
        "risk_segments": risk_segments(route, item.checkpoints, idx),
        "stats": {
            "miles_by_level": item.stats.miles_by_level,
            "avg_risk": round(item.stats.avg_risk, 3),
            "max_level": int(item.stats.max_level),
        },
        "checkpoints": [
            {
                "index": i,
                "mile": round(cp.distance_m / geo.METERS_PER_MILE, 1),
                "lat": round(cp.lat, 5),
                "lon": round(cp.lon, 5),
                "eta": _iso(cp.eta),
                "weather": {
                    "wind_mph": round(cp.conditions.wind_mph, 1),
                    "gust_mph": cp.conditions.gust_mph,
                    "rain_in_hr": round(cp.conditions.rain_in_hr, 3),
                    "snow_in_hr": round(cp.conditions.snow_in_hr, 3),
                    "temperature_f": cp.conditions.temperature_f,
                    "weather_code": cp.conditions.weather_code,
                },
                "risk": cp.assessment.to_dict(),
            }
            for i, cp in enumerate(item.checkpoints)
        ],
    }


def build_plan_response(
    analyzed: Sequence[AnalyzedRoute], departure: datetime, load_lbs: float, interval_miles: float
) -> dict:
    best = recommend(analyzed)
    return {
        "departure": _iso(departure.timestamp()),
        "load_lbs": load_lbs,
        "interval_miles": interval_miles,
        "recommended_id": best.id,
        "recommendation": {
            "route_id": best.id,
            "headline": f"Route {best.id} via {best.route.summary}",
            "reasons": explain(best, analyzed),
            "advisories": advisories(best),
        },
        "routes": [serialize_route(item, departure, best.id) for item in analyzed],
    }
