from __future__ import annotations

import math
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

class FiniteFloatField(serializers.FloatField):
    """FloatField that rejects NaN and infinity (DRF accepts "nan")."""

    def to_internal_value(self, data):
        value = super().to_internal_value(data)
        if not math.isfinite(value):
            raise serializers.ValidationError("Must be a finite number.")
        return value


MAX_DEPARTURE_AHEAD = timedelta(days=7)
MAX_DEPARTURE_PAST = timedelta(hours=1)


class PlaceSerializer(serializers.Serializer):
    """A place either already resolved (lat/lon) or given as free text to geocode."""

    label = serializers.CharField(max_length=200, required=False, allow_blank=True)
    lat = FiniteFloatField(min_value=-90, max_value=90, required=False)
    lon = FiniteFloatField(min_value=-180, max_value=180, required=False)

    def validate(self, attrs):
        has_coords = "lat" in attrs and "lon" in attrs
        if not has_coords and not attrs.get("label", "").strip():
            raise serializers.ValidationError("Provide a place name or coordinates.")
        return attrs


def validate_departure(value):
    now = timezone.now()
    if value < now - MAX_DEPARTURE_PAST:
        raise serializers.ValidationError("Departure must not be in the past.")
    if value > now + MAX_DEPARTURE_AHEAD:
        raise serializers.ValidationError("Departure must be within the next 7 days (forecast range).")
    return value


class PlanRequestSerializer(serializers.Serializer):
    origin = PlaceSerializer()
    destination = PlaceSerializer()
    departure = serializers.DateTimeField(validators=[validate_departure])
    load_lbs = FiniteFloatField(min_value=0, max_value=80_000)
    interval_miles = serializers.ChoiceField(choices=[10, 25, 50], default=25)


# A road trip that fits the 7-day forecast window cannot span more than this.
MAX_CORRIDOR_SPAN_DEG = 40.0


class LonLatField(serializers.ListField):
    """A [lon, lat] pair with finite, in-range values."""

    def __init__(self, **kwargs):
        super().__init__(child=FiniteFloatField(), min_length=2, max_length=2, **kwargs)

    def to_internal_value(self, data):
        values = super().to_internal_value(data)
        # Length validators run after this method, so check before unpacking.
        if len(values) != 2:
            raise serializers.ValidationError("Expected a [lon, lat] pair.")
        lon, lat = values
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            raise serializers.ValidationError("Coordinates out of range.")
        return [lon, lat]


class HeatmapRequestSerializer(serializers.Serializer):
    routes = serializers.ListField(
        child=serializers.ListField(child=LonLatField(), min_length=2, max_length=2000),
        min_length=1,
        max_length=3,
    )
    departure = serializers.DateTimeField(validators=[validate_departure])
    load_lbs = FiniteFloatField(min_value=0, max_value=80_000)

    def validate_routes(self, routes):
        points = [p for route in routes for p in route]
        lons, lats = [p[0] for p in points], [p[1] for p in points]
        if max(lons) - min(lons) > MAX_CORRIDOR_SPAN_DEG or max(lats) - min(lats) > MAX_CORRIDOR_SPAN_DEG:
            raise serializers.ValidationError("Routes cover too large an area for a corridor heatmap.")
        return routes
