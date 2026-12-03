from datetime import datetime, timezone
from unittest.mock import patch

import numpy as np
from django.test import SimpleTestCase

from planner.services import geo
from planner.services.planner import (
    AnalyzedRoute,
    RouteStats,
    analyze_routes,
    build_plan_response,
    checkpoint_distances,
    coverage_spans,
    explain,
    recommend,
)
from planner.services.risk import RiskLevel

from .factories import HOUR, fake_fetch, series, straight_route

DEPARTURE = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
DEP = DEPARTURE.timestamp()
MILE = geo.METERS_PER_MILE


class SamplingTests(SimpleTestCase):
    def test_checkpoints_every_interval_plus_destination(self):
        np.testing.assert_allclose(checkpoint_distances(100 * MILE, 25 * MILE) / MILE, [0, 25, 50, 75, 100])
        np.testing.assert_allclose(checkpoint_distances(110 * MILE, 50 * MILE) / MILE, [0, 50, 100, 110])

    def test_coverage_spans_partition_the_route(self):
        d = checkpoint_distances(110 * MILE, 25 * MILE)
        spans = coverage_spans(d)
        self.assertEqual(spans[0][0], 0.0)
        self.assertAlmostEqual(spans[-1][1], 110 * MILE)
        for (a_start, a_end), (b_start, _) in zip(spans, spans[1:]):
            self.assertAlmostEqual(a_end, b_start)
        self.assertAlmostEqual(sum(e - s for s, e in spans), 110 * MILE)


class EtaWeatherTests(SimpleTestCase):
    def test_weather_is_sampled_at_each_checkpoint_eta(self):
        route = straight_route(length_miles=100, mph=50)  # 2 h trip
        # 5 mph through departure + 1 h, 47 mph from departure + 2 h.
        gusty = series(DEP - HOUR, wind=lambda h: 47.0 if h >= 3 else 5.0)
        with patch("planner.services.planner.fetch_hourly", fake_fetch(lambda lat, lon: gusty)):
            [result] = analyze_routes([route], DEPARTURE, load_lbs=35_000, interval_miles=25)

        etas = [(cp.eta - DEP) / HOUR for cp in result.checkpoints]
        np.testing.assert_allclose(etas, [0, 0.5, 1.0, 1.5, 2.0], atol=0.02)
        levels = [cp.assessment.level for cp in result.checkpoints]
        # Wind is interpolated between hourly values: 5 mph at 1 h, 47 mph at 2 h.
        self.assertEqual(levels[0], RiskLevel.LOW)
        self.assertEqual(levels[-1], RiskLevel.NO_TRAVEL)  # 47 mph + 35,000 lb load
        self.assertAlmostEqual(result.stats.miles_by_level["no_travel"], 12.5, places=0)
        self.assertAlmostEqual(sum(result.stats.miles_by_level.values()), 100, places=0)


def fake(route_id, duration_h, no_travel=0.0, severe=0.0, high=0.0, avg=0.0) -> AnalyzedRoute:
    route = straight_route()
    route.cum_time_s = route.cum_time_s / route.cum_time_s[-1] * duration_h * HOUR
    miles = {"low": 0.0, "moderate": 0.0, "high": high, "severe": severe, "no_travel": no_travel}
    return AnalyzedRoute(route_id, route, [], RouteStats(miles, avg, RiskLevel.LOW))


class RecommendationTests(SimpleTestCase):
    def test_fewest_severe_miles_beats_faster_route(self):
        routes = [fake("A", 5, severe=10), fake("B", 6, high=50, avg=1.5)]
        self.assertEqual(recommend(routes).id, "B")

    def test_no_travel_miles_rank_before_severe(self):
        routes = [fake("A", 5, no_travel=5), fake("B", 6, severe=40)]
        self.assertEqual(recommend(routes).id, "B")

    def test_high_miles_then_average_then_time(self):
        self.assertEqual(recommend([fake("A", 5, high=20), fake("B", 6, high=10)]).id, "B")
        self.assertEqual(recommend([fake("A", 5, avg=0.6), fake("B", 6, avg=0.3)]).id, "B")
        self.assertEqual(recommend([fake("A", 6, avg=0.3), fake("B", 5, avg=0.3)]).id, "B")

    def test_explanations_name_the_deciding_criterion(self):
        best = fake("B", 6)
        routes = [fake("A", 5, severe=10), best, fake("C", 7)]
        reasons = explain(best, routes)
        self.assertIn("Severe miles (10 vs 0)", reasons[0])
        self.assertIn("60 min slower", reasons[1])


class EndToEndScoringTests(SimpleTestCase):
    def test_storm_on_fast_route_recommends_the_dry_one(self):
        fast_stormy = straight_route(lat=40.0, length_miles=100, mph=60, summary="I 80")
        slow_dry = straight_route(lat=42.0, length_miles=120, mph=50, summary="US 20")

        def weather(lat, lon):
            return series(DEP - HOUR, rain=0.6 if lat < 41 else 0.0)

        with patch("planner.services.planner.fetch_hourly", fake_fetch(weather)):
            analyzed = analyze_routes([fast_stormy, slow_dry], DEPARTURE, load_lbs=20_000, interval_miles=10)
        body = build_plan_response(analyzed, DEPARTURE, 20_000, 10)

        self.assertEqual(body["recommended_id"], "B")
        a, b = body["routes"]
        self.assertAlmostEqual(a["stats"]["miles_by_level"]["severe"], 100, places=0)
        self.assertEqual(b["stats"]["max_level"], 0)
        self.assertEqual(len(a["checkpoints"]), 11)
        self.assertEqual(a["risk_segments"][0]["level"], int(RiskLevel.SEVERE))
        self.assertTrue(body["recommendation"]["advisories"] == [])
