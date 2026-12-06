from django.test import SimpleTestCase

from planner.services.risk import RiskLevel, assess, rain_level, snow_level, wind_level

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = RiskLevel


class WindRulesTests(SimpleTestCase):
    def test_base_table(self):
        cases = [
            (0, LOW), (24.9, LOW),
            (25, MODERATE), (34.9, MODERATE),
            (35, HIGH), (44.9, HIGH),
            (45, SEVERE), (54.9, SEVERE),
            (55, NO_TRAVEL), (90, NO_TRAVEL),
        ]  # fmt: skip
        for mph, expected in cases:
            with self.subTest(mph=mph):
                self.assertEqual(wind_level(mph, load_lb=10_000)[0], expected)

    def test_55_mph_is_no_travel_for_any_load(self):
        for load in (0, 30_000, 80_000):
            self.assertEqual(wind_level(55, load), (NO_TRAVEL, False))

    def test_45_to_54_mph_over_30000_lb_is_no_travel(self):
        self.assertEqual(wind_level(45, 30_001), (NO_TRAVEL, True))
        self.assertEqual(wind_level(54.9, 45_000), (NO_TRAVEL, True))
        # The rule says "> 30,000 lb": exactly 30,000 keeps the base level.
        self.assertEqual(wind_level(50, 30_000), (SEVERE, False))

    def test_35_to_44_mph_over_40000_lb_is_severe(self):
        self.assertEqual(wind_level(35, 40_001), (SEVERE, True))
        self.assertEqual(wind_level(44.9, 80_000), (SEVERE, True))
        self.assertEqual(wind_level(40, 40_000), (HIGH, False))
        # 30,001-40,000 lb is only affected from 45 mph up.
        self.assertEqual(wind_level(40, 35_000), (HIGH, False))

    def test_load_never_changes_light_wind(self):
        self.assertEqual(wind_level(34.9, 80_000), (MODERATE, False))
        self.assertEqual(wind_level(10, 80_000), (LOW, False))


class PrecipitationRulesTests(SimpleTestCase):
    def test_rain_table(self):
        cases = [
            (0, LOW), (0.09, LOW),
            (0.10, MODERATE), (0.25, MODERATE),
            (0.26, HIGH), (0.50, HIGH),
            (0.51, SEVERE), (1.00, SEVERE),
            (1.01, NO_TRAVEL),
        ]  # fmt: skip
        for rate, expected in cases:
            with self.subTest(rate=rate):
                self.assertEqual(rain_level(rate), expected)

    def test_snow_table(self):
        cases = [
            (0, LOW), (0.49, LOW),
            (0.5, MODERATE), (1.0, MODERATE),
            (1.1, HIGH), (2.0, HIGH),
            (2.1, SEVERE), (3.0, SEVERE),
            (3.1, NO_TRAVEL),
        ]  # fmt: skip
        for rate, expected in cases:
            with self.subTest(rate=rate):
                self.assertEqual(snow_level(rate), expected)


class OverallAssessmentTests(SimpleTestCase):
    def test_overall_is_the_worst_condition(self):
        result = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=2.5, load_lb=20_000)
        self.assertEqual(result.level, SEVERE)
        self.assertEqual((result.wind, result.rain, result.snow), (LOW, HIGH, SEVERE))
        self.assertEqual(result.drivers, ["snow"])

    def test_calm_weather_has_no_drivers(self):
        result = assess(5, 0, 0, 80_000)
        self.assertEqual(result.level, LOW)
        self.assertEqual(result.drivers, [])

    def test_load_adjustment_is_reported(self):
        result = assess(wind_mph=40, rain_in_hr=0, snow_in_hr=0, load_lb=45_000)
        self.assertEqual(result.level, SEVERE)
        self.assertTrue(result.load_adjusted)
        self.assertEqual(result.drivers, ["wind"])

    def test_tied_conditions_are_all_drivers(self):
        result = assess(wind_mph=30, rain_in_hr=0.2, snow_in_hr=0, load_lb=0)
        self.assertEqual(result.level, MODERATE)
        self.assertEqual(result.drivers, ["wind", "rain"])
