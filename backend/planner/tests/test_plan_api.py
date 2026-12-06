"""End-to-end tests of the plan endpoint with the third-party providers faked."""
from datetime import datetime, timedelta, timezone
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase
from rest_framework.test import APIClient

from planner.errors import UpstreamBusyError
from planner.services import geo, heatmap
from planner.services.routing import Route
from planner.services.weather import Hourly

ORIGIN = (40.0, -100.0)
NOW = datetime(2026, 1, 10, 12, 0, tzinfo=timezone.utc)


def fake_route(bearing: float, miles: float, mph: float, via: str) -> Route:
    """Dog-leg route: out on ``bearing`` for half the distance, then due east."""
    middle = geo.destination_point(ORIGIN, bearing, miles / 2)
    coords = [ORIGIN, middle, geo.destination_point(middle, 90, miles / 2)]
    cum = geo.cumulative_miles(coords)
    return Route(coords, cum, [mile / mph * 3600 for mile in cum], via=via)


# North route is the fastest; south route is slower but stays out of the storm.
NORTH = fake_route(45, 200, 60, "I 80")
SOUTH = fake_route(135, 210, 60, "US 30")
MIDDLE = fake_route(90, 190, 40, "State Route 2")


def fake_forecast(windy_north_of: float | None):
    """Forecast factory: gale-force wind north of a latitude, calm elsewhere."""

    def fetch(keys, start, end):
        first = int(start.replace(hour=0, minute=0).timestamp())
        hours = (int((end - start).total_seconds()) // 3600) + 48
        times = tuple(first + h * 3600 for h in range(hours))
        result = {}
        for lat, lon in keys:
            stormy = windy_north_of is not None and lat > windy_north_of
            wind = 48.0 if stormy else 8.0
            result[(lat, lon)] = Hourly(
                times=times,
                wind_mph=(wind,) * hours,
                gust_mph=(wind + 10,) * hours,
                rain_in=(0.0,) * hours,
                snow_in=(0.0,) * hours,
                temp_f=(35.0,) * hours,
            )
        return result

    return fetch


def payload(**overrides):
    body = {
        "origin": {"lat": ORIGIN[0], "lon": ORIGIN[1]},
        "destination": {"lat": 40.0, "lon": -96.5},
        "departure": (NOW + timedelta(hours=2)).isoformat(),
        "load_lb": 20_000,
        "interval_mi": 25,
    }
    body.update(overrides)
    return body


class PlanApiTestCase(SimpleTestCase):
    """Plan endpoint with routing, weather and the clock faked. Holds no tests itself."""

    def setUp(self):
        cache.clear()
        self.client = APIClient()
        self.routes = mock.patch(
            "planner.services.routing.find_routes", return_value=([NORTH, SOUTH, MIDDLE], True)
        ).start()
        self.forecast = mock.patch(
            "planner.services.weather.fetch_hourly", side_effect=fake_forecast(windy_north_of=40.3)
        ).start()
        mock.patch("planner.views.build_plan", side_effect=self._build_plan_at_fixed_time).start()
        self.addCleanup(mock.patch.stopall)

    @staticmethod
    def _build_plan_at_fixed_time(trip):
        from planner.services.plan import build_plan

        return build_plan(trip, now=NOW)

    def plan(self, **overrides):
        return self.client.post("/api/plan/", payload(**overrides), format="json")


class PlanApiTests(PlanApiTestCase):
    def test_returns_three_scored_routes_with_checkpoints(self):
        response = self.plan()
        self.assertEqual(response.status_code, 200)
        routes = response.json()["routes"]
        self.assertEqual([route["id"] for route in routes], ["A", "B", "C"])
        for route in routes:
            miles = [cp["mile"] for cp in route["checkpoints"]]
            self.assertEqual(miles[0], 0)
            self.assertEqual(miles[-1], route["distance_mi"])
            self.assertEqual(miles[1], 25)
            self.assertAlmostEqual(sum(route["summary"]["miles_by_level"]), route["distance_mi"], delta=0.3)
            # Every checkpoint owns a slice of the route shape, in order.
            ends = [cp["shape_end"] for cp in route["checkpoints"]]
            self.assertEqual(ends, sorted(ends))
            self.assertEqual(ends[-1], len(route["shape"]) - 1)

    def test_checkpoint_eta_is_departure_plus_drive_time(self):
        route = self.plan().json()["routes"][0]  # 60 mph
        departure = NOW + timedelta(hours=2)
        second = route["checkpoints"][1]
        self.assertEqual(second["eta"], (departure + timedelta(minutes=25)).strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(
            route["arrival"],
            (departure + timedelta(seconds=route["duration_s"])).strftime("%Y-%m-%dT%H:%M:%SZ"),
        )

    def test_recommends_the_slower_route_that_avoids_severe_wind(self):
        body = self.plan().json()
        by_id = {route["id"]: route for route in body["routes"]}
        self.assertGreater(by_id["A"]["summary"]["miles_by_level"][3], 0)  # 48 mph -> Severe
        self.assertEqual(by_id["B"]["summary"]["max_level"], 0)
        self.assertEqual(body["recommendation"]["route_id"], "B")
        self.assertTrue(by_id["B"]["recommended"])
        self.assertEqual(by_id["A"]["rank"], 3)
        self.assertIn("more than the fastest option (Route A)", body["recommendation"]["reasons"][1])

    def test_heavy_load_turns_severe_wind_into_no_travel(self):
        body = self.plan(load_lb=45_000).json()
        north = body["routes"][0]
        self.assertGreater(north["summary"]["miles_by_level"][4], 0)
        self.assertEqual(north["summary"]["miles_by_level"][3], 0)
        stormy = next(cp for cp in north["checkpoints"] if cp["level"] == 4)
        self.assertTrue(stormy["load_adjusted"])
        self.assertEqual(stormy["drivers"], ["wind"])

    def test_calm_weather_recommends_the_fastest_route(self):
        self.forecast.side_effect = fake_forecast(windy_north_of=None)
        body = self.plan().json()
        self.assertEqual(body["recommendation"]["route_id"], "A")
        self.assertIsNone(body["recommendation"]["advisory"])

    def test_advisory_when_every_route_is_blocked(self):
        self.forecast.side_effect = fake_forecast(windy_north_of=-90)
        body = self.plan(load_lb=45_000).json()
        self.assertEqual(body["recommendation"]["advisory_level"], 4)

    def test_heatmap_covers_49_hours_for_every_corridor_cell(self):
        grid = self.plan().json()["heatmap"]
        self.assertEqual(len(grid["hours"]), heatmap.HEATMAP_HOURS + 1)
        self.assertTrue(0 < len(grid["cells"]) <= grid["rows"] * grid["cols"])
        for layer in ("risk", "wind", "rain", "snow"):
            self.assertEqual(len(grid["layers"][layer]), heatmap.HEATMAP_HOURS + 1)
            self.assertEqual(len(grid["layers"][layer][0]), len(grid["cells"]))
        (south, west), (north, east) = grid["bounds"]
        self.assertTrue(south < 40 < north and west < -100 and east > -96.5)

    def test_truck_position_per_heatmap_hour(self):
        positions = self.plan(departure=(NOW + timedelta(minutes=30)).isoformat()).json()["routes"][0][
            "hourly_positions"
        ]
        self.assertIsNone(positions[0])  # 12:00, half an hour before departure
        self.assertIsNotNone(positions[1])  # 13:00, on the road
        self.assertIsNone(positions[5])  # 17:00, arrived (3 h 20 min trip)

    def test_fewer_than_three_routes_is_reported(self):
        self.routes.return_value = ([NORTH, SOUTH], True)
        body = self.plan().json()
        self.assertEqual(len(body["routes"]), 2)
        self.assertIn("two distinct", body["notices"][0])

    def test_rejects_invalid_input(self):
        cases = {
            "interval_mi": 30,
            "load_lb": -5,
            "departure": "tomorrow-ish",
            "origin": {"lat": 120, "lon": 0},
        }
        for field, value in cases.items():
            with self.subTest(field=field):
                response = self.plan(**{field: value})
                self.assertEqual(response.status_code, 400)
                self.assertIn(field, response.json())

    def test_rejects_departure_outside_the_forecast_window(self):
        past = self.plan(departure=(NOW - timedelta(hours=3)).isoformat())
        self.assertEqual(past.status_code, 422)
        self.assertIn("past", past.json()["detail"])
        far = self.plan(departure=(NOW + timedelta(days=13)).isoformat())
        self.assertEqual(far.status_code, 422)
        self.assertIn("12 days", far.json()["detail"])

    def test_provider_failure_becomes_a_readable_error(self):
        self.forecast.side_effect = UpstreamBusyError("The weather service is busy right now.")
        response = self.plan()
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"detail": "The weather service is busy right now."})


class GeocodeApiTests(SimpleTestCase):
    def setUp(self):
        cache.clear()
        self.client = APIClient()

    def test_short_query_is_rejected(self):
        self.assertEqual(self.client.get("/api/geocode/", {"q": "ch"}).status_code, 400)

    @mock.patch("planner.services.geocoding.request_json")
    def test_results_are_labelled_and_deduplicated(self, request_json):
        feature = {
            "geometry": {"coordinates": [-87.6244, 41.8756]},
            "properties": {"name": "Chicago", "city": "Chicago", "state": "Illinois", "country": "United States"},
        }
        request_json.return_value = {"features": [feature, feature, {"geometry": {}, "properties": {}}]}
        response = self.client.get("/api/geocode/", {"q": "chicago"})
        self.assertEqual(
            response.json(),
            {
                "results": [
                    {
                        "label": "Chicago, Illinois, United States",
                        "lat": 41.8756,
                        "lon": -87.6244,
                        "country": "United States",
                    }
                ],
                "too_broad": None,
            },
        )

    @mock.patch("planner.services.geocoding.request_json")
    def test_whole_countries_and_states_are_not_offered(self, request_json):
        def feature(name, kind):
            return {
                "geometry": {"coordinates": [-100.0, 50.0]},
                "properties": {"name": name, "type": kind, "country": "Canada"},
            }

        request_json.return_value = {"features": [feature("Canada", "country"), feature("Canada", "city")]}
        body = self.client.get("/api/geocode/", {"q": "canada"}).json()
        self.assertEqual(body, {"results": [], "too_broad": "Canada"})

        cache.clear()
        request_json.return_value = {"features": [feature("Winnipeg", "city"), feature("Manitoba", "state")]}
        body = self.client.get("/api/geocode/", {"q": "winnipeg"}).json()
        self.assertEqual([place["label"] for place in body["results"]], ["Winnipeg, Canada"])
        self.assertIsNone(body["too_broad"])
