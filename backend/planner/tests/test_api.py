from datetime import datetime, timedelta, timezone
from unittest.mock import patch

from django.core.cache import cache
from django.test import SimpleTestCase

from planner.services.routing import RoutingError

from .factories import HOUR, fake_fetch, series, straight_route


def _departure():
    return (datetime.now(timezone.utc) + timedelta(hours=2)).replace(microsecond=0)


def _calm(lat, lon):
    return series(datetime.now(timezone.utc).timestamp() - HOUR, hours=96)


class PlanApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.body = {
            "origin": {"label": "A", "lat": 40.0, "lon": -100.0},
            "destination": {"label": "B", "lat": 40.0, "lon": -98.0},
            "departure": _departure().isoformat(),
            "load_lbs": 30_000,
            "interval_miles": 25,
        }

    def post(self, body):
        return self.client.post("/api/plan", body, content_type="application/json")

    @patch("planner.services.planner.fetch_hourly", fake_fetch(_calm))
    @patch("planner.services.planner.get_route_options")
    def test_returns_three_scored_routes_with_recommendation(self, get_routes):
        get_routes.return_value = [
            straight_route(length_miles=100, mph=55),
            straight_route(lat=40.5, length_miles=110, mph=55),
            straight_route(lat=39.5, length_miles=120, mph=55),
        ]
        resp = self.post(self.body)
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual([r["id"] for r in data["routes"]], ["A", "B", "C"])
        self.assertEqual(data["recommended_id"], "A")  # equal risk -> fastest
        route = data["routes"][0]
        self.assertEqual(len(route["checkpoints"]), 5)
        self.assertEqual(len(route["geometry"]), len(route["times_s"]))
        for key in ("eta", "weather", "risk", "mile"):
            self.assertIn(key, route["checkpoints"][0])

    def test_validation_errors(self):
        bad = dict(self.body, interval_miles=15, load_lbs=-1, departure="2001-01-01T00:00:00Z")
        resp = self.post(bad)
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(set(resp.json()), {"interval_miles", "load_lbs", "departure"})

    def test_place_needs_name_or_coordinates(self):
        resp = self.post(dict(self.body, origin={"label": " "}))
        self.assertEqual(resp.status_code, 400)

    @patch("planner.services.planner.get_route_options", side_effect=RoutingError("none"))
    def test_routing_failure_is_reported(self, _):
        resp = self.post(self.body)
        self.assertEqual(resp.status_code, 422)
        self.assertIn("error", resp.json())


class HeatmapApiTests(SimpleTestCase):
    @patch("planner.services.heatmap.fetch_hourly", fake_fetch(_calm))
    def test_returns_hourly_weights_per_point(self):
        body = {
            "routes": [[[-100.0, 40.0], [-99.0, 40.0], [-98.0, 40.2]]],
            "departure": _departure().isoformat(),
            "load_lbs": 10_000,
        }
        resp = self.client.post("/api/heatmap", body, content_type="application/json")
        self.assertEqual(resp.status_code, 200, resp.content)
        data = resp.json()
        self.assertEqual(data["hours"], 48)
        self.assertGreater(len(data["points"]), 20)
        self.assertLessEqual(len(data["points"]), 220)
        self.assertEqual(len(data["weights"]), len(data["points"]))
        self.assertTrue(all(len(w) == 49 for w in data["weights"]))


class InputHardeningTests(SimpleTestCase):
    def heatmap(self, routes):
        body = {"routes": routes, "departure": _departure().isoformat(), "load_lbs": 10_000}
        return self.client.post("/api/heatmap", body, content_type="application/json")

    def test_heatmap_rejects_non_finite_and_out_of_range_coordinates(self):
        for bad in (["nan", 40.0], [-100.0, "inf"], [-200.0, 40.0], [-100.0, 95.0], [-100.0], [1, 2, 3], "x"):
            with self.subTest(bad=bad):
                self.assertEqual(self.heatmap([[[-100.0, 40.0], bad]]).status_code, 400)

    def test_heatmap_rejects_continent_spanning_corridor(self):
        self.assertEqual(self.heatmap([[[-170.0, 10.0], [10.0, 70.0]]]).status_code, 400)

    def test_plan_rejects_nan_numbers(self):
        body = {
            "origin": {"label": "A", "lat": "nan", "lon": -100.0},
            "destination": {"label": "B", "lat": 40.0, "lon": -98.0},
            "departure": _departure().isoformat(),
            "load_lbs": "nan",
        }
        resp = self.client.post("/api/plan", body, content_type="application/json")
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(set(resp.json()), {"origin", "load_lbs"})
