from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from planner.services import weather

from .factories import HOUR, series

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc).timestamp()


class ConditionsAtTests(SimpleTestCase):
    def setUp(self):
        self.s = series(T0, hours=6, wind=lambda h: 10.0 * h, rain=lambda h: h / 10)

    def test_wind_is_interpolated(self):
        self.assertAlmostEqual(self.s.conditions_at(T0 + 1.5 * HOUR).wind_mph, 15.0)

    def test_precipitation_uses_the_hour_ending_after_eta(self):
        # Value stamped 02:00 is the 01:00-02:00 accumulation, so ETA 01:30 reads it.
        self.assertAlmostEqual(self.s.conditions_at(T0 + 1.5 * HOUR).rain_in_hr, 0.2)
        self.assertAlmostEqual(self.s.conditions_at(T0 + 2 * HOUR).rain_in_hr, 0.2)

    def test_times_outside_range_are_clamped(self):
        self.assertAlmostEqual(self.s.conditions_at(T0 + 99 * HOUR).rain_in_hr, 0.5)


def _payload(n_hours=48):
    return {
        "time": [T0 + i * HOUR for i in range(n_hours)],
        "wind_speed_10m": [10.0] * n_hours,
        "wind_gusts_10m": [15.0] * n_hours,
        "rain": [0.1] * n_hours,
        "showers": [None] * n_hours,
        "snowfall": [0.0] * n_hours,
        "temperature_2m": [40.0] * n_hours,
        "weather_code": [61] * n_hours,
    }


class FetchHourlyTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.start = datetime.now(timezone.utc)
        self.end = self.start + timedelta(hours=10)

    def test_nearby_points_share_a_lookup_and_results_are_cached(self):
        calls = []

        def fake_batch(cells, start_date, end_date):
            calls.append(list(cells))
            return [_payload() for _ in cells]

        points = [(40.001, -100.001), (40.002, -100.002), (41.0, -101.0)]
        with patch.object(weather, "_fetch_batch", side_effect=fake_batch):
            out = weather.fetch_hourly(points, self.start, self.end)
            self.assertEqual(len(out), 3)
            self.assertEqual(sum(len(c) for c in calls), 2)  # first two snap to one cell
            weather.fetch_hourly(points, self.start, self.end)
            self.assertEqual(len(calls), 1)  # second call served from cache

        self.assertAlmostEqual(out[0].rain_in[0], 0.1)  # null showers treated as 0

    def test_rejects_trips_beyond_forecast_horizon(self):
        with self.assertRaises(weather.WeatherError):
            weather.fetch_hourly([(40, -100)], self.start, self.start + timedelta(days=20))


class WeatherErrorTests(SimpleTestCase):
    def test_upstream_errors_do_not_leak_details_or_api_key(self):
        import requests

        secret = "secret-key-123"
        boom = requests.ConnectionError(f"failed GET ...?apikey={secret}")
        with self.settings(OPEN_METEO_API_KEY=secret), patch("planner.services.weather.requests.get", side_effect=boom):
            with self.assertLogs("planner.services.weather", "WARNING") as logs:
                with self.assertRaises(weather.WeatherError) as ctx:
                    weather._fetch_batch([(40.0, -100.0)], "2030-01-01", "2030-01-02")
        self.assertNotIn(secret, str(ctx.exception))
        self.assertNotIn(secret, "\n".join(logs.output))
        self.assertIn("ConnectionError", "\n".join(logs.output))
