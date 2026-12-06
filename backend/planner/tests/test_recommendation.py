from django.test import SimpleTestCase

from planner.services.checkpoints import Checkpoint
from planner.services.recommendation import Candidate, RouteSummary, recommend, summarize
from planner.services.risk import RiskLevel, assess

LOW, MODERATE, HIGH, SEVERE, NO_TRAVEL = RiskLevel


def candidate(name, hours, *, no_travel=0.0, severe=0.0, high=0.0, average=0.0):
    miles = {LOW: 100.0, MODERATE: 0.0, HIGH: high, SEVERE: severe, NO_TRAVEL: no_travel}
    return Candidate(name, hours * 3600, RouteSummary(miles, average, LOW))


def best(candidates):
    return candidates[recommend(candidates).order[0]].name


class RankingTests(SimpleTestCase):
    def test_fewest_severe_miles_wins_over_everything_below_it(self):
        routes = [
            candidate("A", 5, severe=20, high=0, average=0.5),
            candidate("B", 9, severe=5, high=80, average=2.0),
        ]
        self.assertEqual(best(routes), "B")

    def test_high_miles_break_a_severe_tie(self):
        routes = [
            candidate("A", 5, severe=10, high=40, average=0.4),
            candidate("B", 8, severe=10, high=15, average=1.9),
        ]
        self.assertEqual(best(routes), "B")

    def test_average_risk_breaks_a_high_tie(self):
        routes = [candidate("A", 5, average=0.80), candidate("B", 7, average=0.35)]
        self.assertEqual(best(routes), "B")

    def test_travel_time_breaks_a_full_weather_tie(self):
        routes = [candidate("A", 6.5), candidate("B", 6.0), candidate("C", 7.0)]
        self.assertEqual(recommend(routes).order, [1, 0, 2])

    def test_no_travel_miles_outrank_severe_miles(self):
        routes = [
            candidate("A", 5, no_travel=10, severe=0),
            candidate("B", 6, no_travel=0, severe=60),
        ]
        self.assertEqual(best(routes), "B")

    def test_negligible_differences_fall_through_to_the_next_criterion(self):
        routes = [
            candidate("A", 6, severe=10.04, average=0.501),
            candidate("B", 5, severe=10.0, average=0.504),
        ]
        self.assertEqual(best(routes), "B")


class ExplanationTests(SimpleTestCase):
    def test_reason_names_the_deciding_criterion(self):
        verdict = recommend([candidate("A", 5, severe=30), candidate("B", 6)])
        self.assertIn("Avoids the 30 mi of Severe", verdict.reasons[0])
        self.assertIn("A", verdict.reasons[0])
        self.assertIn("1 h more than the fastest", verdict.reasons[1])

    def test_weather_tie_is_explained_by_time(self):
        verdict = recommend([candidate("A", 5), candidate("B", 5.5)])
        self.assertIn("30 min faster", verdict.reasons[0])
        self.assertEqual(len(verdict.reasons), 1)

    def test_single_route(self):
        verdict = recommend([candidate("A", 5)])
        self.assertEqual(verdict.order, [0])
        self.assertIn("only drivable", verdict.reasons[0])

    def test_advisory_when_best_route_is_still_dangerous(self):
        blocked = recommend([candidate("A", 5, no_travel=12), candidate("B", 6, no_travel=30)])
        self.assertEqual(blocked.advisory_level, NO_TRAVEL)
        self.assertIn("Do not dispatch", blocked.advisory)

        severe = recommend([candidate("A", 5, severe=12)])
        self.assertEqual(severe.advisory_level, SEVERE)

        clear = recommend([candidate("A", 5, high=40)])
        self.assertIsNone(clear.advisory)


class SummaryTests(SimpleTestCase):
    def test_miles_and_average_are_distance_weighted(self):
        def checkpoint(start, end, wind):
            cp = Checkpoint(mile=start, position=(0, 0), drive_seconds=0,
                            segment_start_mi=start, segment_end_mi=end)  # fmt: skip
            cp.assessment = assess(wind, 0, 0, load_lb=0)
            return cp

        summary = summarize([checkpoint(0, 50, 10), checkpoint(50, 80, 40), checkpoint(80, 100, 50)])
        self.assertEqual(summary.miles_by_level[LOW], 50)
        self.assertEqual(summary.miles_by_level[HIGH], 30)
        self.assertEqual(summary.miles_by_level[SEVERE], 20)
        self.assertAlmostEqual(summary.average_risk, (0 * 50 + 2 * 30 + 3 * 20) / 100)
        self.assertEqual(summary.max_level, SEVERE)
