from django.test import SimpleTestCase

from planner.services.risk import (
    RAIN_BANDS_IN_HR,
    SNOW_BANDS_IN_HR,
    WIND_BANDS_MPH,
    Conditions,
    RiskLevel,
    assess,
    classify,
    continuous_score,
)

L, M, H, S, N = RiskLevel


class WindBandTests(SimpleTestCase):
    def test_bands(self):
        cases = [(0, L), (24.9, L), (25, M), (34.9, M), (35, H), (44.9, H), (45, S), (54.9, S), (55, N), (80, N)]
        for wind, expected in cases:
            with self.subTest(wind=wind):
                self.assertEqual(classify(wind, WIND_BANDS_MPH), expected)


class RainBandTests(SimpleTestCase):
    def test_bands(self):
        cases = [(0, L), (0.09, L), (0.10, M), (0.24, M), (0.25, H), (0.49, H), (0.50, S), (1.00, S), (1.01, N)]
        for rain, expected in cases:
            with self.subTest(rain=rain):
                self.assertEqual(classify(rain, RAIN_BANDS_IN_HR), expected)


class SnowBandTests(SimpleTestCase):
    def test_bands(self):
        cases = [(0, L), (0.49, L), (0.5, M), (0.99, M), (1.0, H), (1.99, H), (2.0, S), (3.0, S), (3.01, N)]
        for snow, expected in cases:
            with self.subTest(snow=snow):
                self.assertEqual(classify(snow, SNOW_BANDS_IN_HR), expected)


class LoadRuleTests(SimpleTestCase):
    def level(self, wind, load):
        return assess(Conditions(wind_mph=wind, rain_in_hr=0, snow_in_hr=0), load).level

    def test_55_mph_is_no_travel_for_any_load(self):
        self.assertEqual(self.level(55, 0), N)
        self.assertEqual(self.level(60, 10_000), N)

    def test_45_54_mph_over_30k_is_no_travel(self):
        self.assertEqual(self.level(45, 30_001), N)
        self.assertEqual(self.level(54, 45_000), N)
        self.assertEqual(self.level(50, 30_000), S)  # rule is strictly > 30,000 lb

    def test_35_44_mph_over_40k_is_severe(self):
        self.assertEqual(self.level(35, 40_001), S)
        self.assertEqual(self.level(44, 80_000), S)
        self.assertEqual(self.level(40, 40_000), H)  # rule is strictly > 40,000 lb

    def test_load_does_not_change_lower_wind(self):
        self.assertEqual(self.level(30, 80_000), M)
        self.assertEqual(self.level(10, 80_000), L)

    def test_load_rule_reported_as_driver(self):
        result = assess(Conditions(wind_mph=47, rain_in_hr=0, snow_in_hr=0), 35_000)
        self.assertIn("load > 30,000 lb", result.drivers[0])


class CombinedAssessmentTests(SimpleTestCase):
    def test_worst_condition_wins(self):
        result = assess(Conditions(wind_mph=30, rain_in_hr=0.6, snow_in_hr=0.7), 10_000)
        self.assertEqual(result.level, S)
        self.assertEqual((result.wind_level, result.rain_level, result.snow_level), (M, S, M))
        self.assertEqual(result.drivers, ["Rain 0.60 in/hr"])

    def test_calm_weather_has_no_drivers(self):
        result = assess(Conditions(wind_mph=5, rain_in_hr=0, snow_in_hr=0), 10_000)
        self.assertEqual(result.level, L)
        self.assertEqual(result.drivers, [])


class ContinuousScoreTests(SimpleTestCase):
    def test_matches_discrete_thresholds(self):
        self.assertAlmostEqual(float(continuous_score(25, 0, 0, 0)), 1.0)
        self.assertAlmostEqual(float(continuous_score(0, 0.5, 0, 0)), 3.0)
        self.assertAlmostEqual(float(continuous_score(0, 0, 3.5, 0)), 4.0)
        self.assertAlmostEqual(float(continuous_score(5, 0, 0, 0)), 0.0)

    def test_load_rules_raise_floor(self):
        self.assertEqual(float(continuous_score(46, 0, 0, 35_000)), 4.0)
        self.assertEqual(float(continuous_score(36, 0, 0, 45_000)), 3.0)
        self.assertLess(float(continuous_score(36, 0, 0, 20_000)), 3.0)
