"""Trips that leave the country, and trips no truck can drive at all."""
from unittest import mock

from django.core.cache import cache
from django.test import SimpleTestCase

from planner.errors import NoRoadLinkError, RemotePlaceError
from planner.services import routing
from planner.tests.test_plan_api import NORTH, PlanApiTestCase, payload

CALIFORNIA = (36.7783, -119.4179)
TEHRAN = (35.6892, 51.3890)


class SnappedEndsTests(SimpleTestCase):
    """The router moves each end to the nearest usable road; a big move means no road link."""

    def setUp(self):
        cache.clear()

    def find(self, origin, destination, route):
        with mock.patch.object(routing.OsrmEngine, "routes", return_value=[route]), mock.patch.object(
            routing.ValhallaEngine, "routes", return_value=[route]
        ):
            return routing.find_routes(origin, destination)

    def test_route_that_starts_an_ocean_away_is_rejected(self):
        # What OSRM really does for California to Tehran: the route begins in Portugal.
        with self.assertRaises(NoRoadLinkError) as raised:
            self.find(CALIFORNIA, NORTH.coords[-1], NORTH)
        self.assertEqual(raised.exception.unreachable, "origin")

    def test_route_that_ends_far_from_the_destination_is_rejected(self):
        with self.assertRaises(NoRoadLinkError) as raised:
            self.find(NORTH.coords[0], TEHRAN, NORTH)
        self.assertEqual(raised.exception.unreachable, "destination")


    def test_point_in_the_wilderness_asks_for_a_town_instead(self):
        # The centre point of Canada is about 100 miles from the nearest road.
        remote = (NORTH.coords[-1][0] + 1.5, NORTH.coords[-1][1])
        with self.assertRaises(RemotePlaceError) as raised:
            self.find(NORTH.coords[0], remote, NORTH)
        self.assertIn("Pick a town", raised.exception.message)


class BorderApiTests(PlanApiTestCase):
    def trip(self, origin_country, destination_country):
        body = payload()
        body["origin"]["country"] = origin_country
        body["destination"]["country"] = destination_country
        return self.client.post("/api/plan/", body, format="json")

    def test_no_road_link_names_both_countries_and_suggests_sea_freight(self):
        self.routes.side_effect = NoRoadLinkError("origin")
        response = self.trip("United States", "Iran")
        self.assertEqual(response.status_code, 422)
        detail = response.json()["detail"]
        self.assertIn("United States and Iran", detail)
        self.assertIn("sea", detail)

    def test_no_road_link_without_country_names_still_explains(self):
        self.routes.side_effect = NoRoadLinkError("destination")
        response = self.plan()
        self.assertEqual(response.status_code, 422)
        self.assertIn("No road reaches the destination", response.json()["detail"])

    def test_cross_border_trip_by_road_gets_a_notice(self):
        notices = self.trip("United States", "Canada").json()["notices"]
        self.assertTrue(any("United States" in notice and "Canada" in notice for notice in notices))

    def test_trip_inside_one_country_has_no_border_notice(self):
        notices = self.trip("United States", "united states").json()["notices"]
        self.assertFalse(any("Border" in notice for notice in notices))
