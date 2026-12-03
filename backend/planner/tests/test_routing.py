from unittest.mock import patch

from django.test import SimpleTestCase

from planner.services import routing
from planner.services.routing import Provider, RoutingError, get_route_options

from .factories import straight_route

ORIGIN, DEST = (40.0, -100.0), (40.0, -98.0)


def provider(name, routes, detours=(), fail=False):
    def fetch(waypoints, load_lbs, alternates, *args):
        if fail:
            raise RoutingError("down")
        return list(routes)

    def detour_candidates(origin, destination, fastest, load_lbs):
        for route in detours:
            yield lambda route=route: route

    return Provider(name, fetch, detour_candidates)


class RouteOptionTests(SimpleTestCase):
    def test_tops_up_with_distinct_reasonable_detours(self):
        main = straight_route(lat=40.0, mph=60)
        duplicate = straight_route(lat=40.0, mph=55)  # same road, slower
        too_slow = straight_route(lat=41.0, mph=20)
        north = straight_route(lat=40.5, mph=50)
        south = straight_route(lat=39.5, mph=45)
        fake = provider("fake", [main], [duplicate, too_slow, north, south])
        with patch.object(routing, "PROVIDERS", (fake,)):
            routes = get_route_options(ORIGIN, DEST, 20_000)
        self.assertEqual([r.coords[0, 0] for r in routes], [40.0, 40.5, 39.5])

    def test_falls_back_to_next_provider(self):
        good = provider("backup", [straight_route(), straight_route(lat=40.5), straight_route(lat=39.5)])
        with patch.object(routing, "PROVIDERS", (provider("down", [], fail=True), good)):
            self.assertEqual(len(get_route_options(ORIGIN, DEST, 0)), 3)

    def test_raises_when_every_provider_fails(self):
        with patch.object(routing, "PROVIDERS", (provider("down", [], fail=True),)):
            with self.assertRaises(RoutingError):
                get_route_options(ORIGIN, DEST, 0)
