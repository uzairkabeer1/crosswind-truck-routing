from django.test import SimpleTestCase

from planner.services import geo
from planner.services.checkpoints import build_checkpoints, checkpoint_miles
from planner.services.routing import Route
from planner.services.weather import Hourly, choose_resolution, conditions_at, weather_key


def straight_route(miles: float, mph: float = 50.0) -> Route:
    """A route due east along the equator, driven at a constant speed."""
    coords = [(0.0, 0.0), geo.destination_point((0.0, 0.0), 90, miles)]
    cum = geo.cumulative_miles(coords)
    return Route(coords, cum, [0.0, cum[-1] / mph * 3600])


class GeoTests(SimpleTestCase):
    def test_haversine_known_distance(self):
        chicago, indianapolis = (41.8781, -87.6298), (39.7684, -86.1581)
        self.assertAlmostEqual(geo.haversine_miles(chicago, indianapolis), 164.5, delta=1.5)

    def test_decode_polyline(self):
        # Reference string from the polyline algorithm documentation (precision 5).
        decoded = geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
        self.assertEqual(decoded, [(38.5, -120.2), (40.7, -120.95), (43.252, -126.453)])

    def test_simplify_keeps_corners_and_drops_collinear_points(self):
        line = [(0.0, 0.0), (0.0, 0.5), (0.0, 1.0), (1.0, 1.0)]
        self.assertEqual(geo.simplify_indices(line, tolerance_mi=0.1), [0, 2, 3])

    def test_mercator_round_trip(self):
        for lat in (-60.0, 0.0, 41.9, 70.0):
            self.assertAlmostEqual(geo.inverse_mercator_y(geo.mercator_y(lat)), lat)


class CheckpointTests(SimpleTestCase):
    def test_markers_cover_origin_every_interval_and_destination(self):
        self.assertEqual(checkpoint_miles(120, 50), [0, 50, 100, 120])
        self.assertEqual(checkpoint_miles(100, 25), [0, 25, 50, 75, 100])

    def test_marker_on_top_of_destination_is_dropped(self):
        self.assertEqual(checkpoint_miles(100.4, 50), [0, 50, 100.4])

    def test_trip_shorter_than_interval_has_both_ends(self):
        self.assertEqual(checkpoint_miles(7.4, 25), [0, 7.4])

    def test_segments_tile_the_whole_route(self):
        route = straight_route(137.0)
        for interval in (10, 25, 50):
            checkpoints = build_checkpoints(route, interval)
            self.assertEqual(checkpoints[0].segment_start_mi, 0)
            self.assertAlmostEqual(checkpoints[-1].segment_end_mi, route.distance_mi)
            for before, after in zip(checkpoints, checkpoints[1:]):
                self.assertEqual(before.segment_end_mi, after.segment_start_mi)
            self.assertAlmostEqual(sum(cp.segment_miles for cp in checkpoints), route.distance_mi)

    def test_eta_follows_drive_time(self):
        checkpoints = build_checkpoints(straight_route(100.0, mph=50), 25)
        self.assertEqual([round(cp.drive_seconds) for cp in checkpoints], [0, 1800, 3600, 5400, 7200])
        self.assertAlmostEqual(geo.haversine_miles((0.0, 0.0), checkpoints[2].position), 50, places=3)


class ForecastLookupTests(SimpleTestCase):
    series = Hourly(
        times=(0, 3600, 7200),
        wind_mph=(10.0, 30.0, 50.0),
        gust_mph=(15.0, 45.0, 60.0),
        rain_in=(0.0, 0.2, 0.6),
        snow_in=(0.0, 0.0, 1.5),
        temp_f=(40.0, 38.0, 30.0),
    )

    def test_wind_is_interpolated_between_hours(self):
        self.assertAlmostEqual(conditions_at(self.series, 1800).wind_mph, 20.0)
        self.assertAlmostEqual(conditions_at(self.series, 3600).wind_mph, 30.0)

    def test_precipitation_uses_the_hour_being_driven(self):
        # 00:30 falls in the hour ending 01:00; 01:30 in the hour ending 02:00.
        self.assertEqual(conditions_at(self.series, 1800).rain_in_hr, 0.2)
        halfway = conditions_at(self.series, 5400)
        self.assertEqual((halfway.rain_in_hr, halfway.snow_in_hr), (0.6, 1.5))

    def test_gust_is_the_worse_of_the_surrounding_hours(self):
        self.assertEqual(conditions_at(self.series, 1800).gust_mph, 45.0)
        self.assertEqual(conditions_at(self.series, 3600).gust_mph, 45.0)

    def test_lookup_key_snaps_to_grid(self):
        self.assertEqual(weather_key((41.8781, -87.6298)), (41.88, -87.63))
        self.assertEqual(weather_key((41.8781, -87.6298), 0.25), (42.0, -87.75))

    def test_resolution_coarsens_only_when_over_budget(self):
        points = [(40.0, -100.0 + i * 0.03) for i in range(100)]
        self.assertEqual(choose_resolution(points, budget=100), 0.01)
        self.assertEqual(choose_resolution(points, budget=40), 0.1)
