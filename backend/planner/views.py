from __future__ import annotations

import logging

import numpy as np
from django.conf import settings
from django.http import FileResponse, Http404
from rest_framework import status
from rest_framework.decorators import api_view
from rest_framework.response import Response

from .serializers import HeatmapRequestSerializer, PlanRequestSerializer
from .services import geocoding
from .services.heatmap import build_heatmap
from .services.planner import build_plan_response, plan_routes
from .services.routing import RoutingError
from .services.weather import WeatherError

logger = logging.getLogger(__name__)


def _error(message: str, code: int) -> Response:
    return Response({"error": message}, status=code)


def _resolve(place: dict, role: str):
    """Return (lat, lon, label), geocoding free text when no coordinates were given."""
    if "lat" in place and "lon" in place:
        return place["lat"], place["lon"], place.get("label") or f"{place['lat']:.4f}, {place['lon']:.4f}"
    matches = geocoding.search(place["label"], limit=1)
    if not matches:
        raise geocoding.GeocodingError(f"Could not find the {role} '{place['label']}'.")
    m = matches[0]
    return m["lat"], m["lon"], m["label"]


@api_view(["GET"])
def health(request):
    return Response({"status": "ok"})


@api_view(["GET"])
def geocode(request):
    query = request.query_params.get("q", "").strip()
    if len(query) < 2:
        return Response({"results": []})
    try:
        return Response({"results": geocoding.search(query)})
    except geocoding.GeocodingError as exc:
        return _error(str(exc), status.HTTP_502_BAD_GATEWAY)


@api_view(["POST"])
def plan(request):
    serializer = PlanRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    try:
        o_lat, o_lon, o_label = _resolve(data["origin"], "origin")
        d_lat, d_lon, d_label = _resolve(data["destination"], "destination")
        analyzed = plan_routes((o_lat, o_lon), (d_lat, d_lon), data["departure"], data["load_lbs"], data["interval_miles"])
    except geocoding.GeocodingError as exc:
        return _error(str(exc), status.HTTP_400_BAD_REQUEST)
    except RoutingError as exc:
        logger.warning("Routing failed: %s", exc)
        return _error("No drivable truck route was found between these places.", status.HTTP_422_UNPROCESSABLE_ENTITY)
    except WeatherError as exc:
        return _error(str(exc), status.HTTP_503_SERVICE_UNAVAILABLE)

    body = build_plan_response(analyzed, data["departure"], data["load_lbs"], data["interval_miles"])
    body["origin"] = {"label": o_label, "lat": o_lat, "lon": o_lon}
    body["destination"] = {"label": d_label, "lat": d_lat, "lon": d_lon}
    return Response(body)


@api_view(["POST"])
def heatmap(request):
    serializer = HeatmapRequestSerializer(data=request.data)
    serializer.is_valid(raise_exception=True)
    data = serializer.validated_data
    # Browser sends [lon, lat]; services use (lat, lon).
    lines = [np.array(route, dtype=float)[:, ::-1] for route in data["routes"]]
    try:
        return Response(build_heatmap(lines, data["departure"], data["load_lbs"]))
    except WeatherError as exc:
        return _error(str(exc), status.HTTP_503_SERVICE_UNAVAILABLE)


def frontend(request):
    """Serve the built single-page app; its hashed assets are served by WhiteNoise."""
    index = settings.FRONTEND_DIST / "index.html"
    if not index.exists():
        raise Http404("Frontend not built. Run `npm run build` in frontend/ or use the Vite dev server.")
    response = FileResponse(open(index, "rb"), content_type="text/html")
    response["Cache-Control"] = "no-cache"  # always pick up the latest asset hashes
    return response
