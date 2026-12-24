"""Synthetic data only: no value here is a real award price or a real seat."""
import json
import sqlite3
import unittest
from datetime import datetime, timezone

import tracker

NOW = datetime(2026, 12, 24, 12, tzinfo=timezone.utc)
WATCH = {"id": "r", "origin": "LHR", "destination": "SIN", "date": "2030-01-29",
         "flights": ["QR0010", "QR0942"], "programs": ["qatar"]}
CONFIG = {"passengers": 1, "cabin": "business", "stale_after_hours": 24,
          "programs": {"qatar": {"label": "Qatar"}}, "watches": [WATCH]}


def trip(flights="QR10, QR942", points=1000, **extra):
    return {"FlightNumbers": flights, "MileageCost": points, "Cabin": "business",
            "TotalTaxes": 12345, "TaxesCurrency": "EUR", "RemainingSeats": 1,
            "UpdatedAt": "2026-12-24T10:00:00Z", **extra}


class Fake:
    def __init__(self, *trips, source="qatar", error=None, tracked=True):
        self._trips, self.source, self.error = trips, source, error
        self.tracked = tracked

    def search(self, *args):
        if self.error:
            raise tracker.ApiError(self.error)
        return [{"ID": "a", "Source": self.source, "Date": "2030-01-29"}]

    def routes(self, _program):
        return {("LHR", "SIN")} if self.tracked else set()

    def trips(self, _id):
        return self._trips


class Tests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.executescript(tracker.SCHEMA)
        self.lines = []

    def run_with(self, client):
        return tracker.run(CONFIG, client, self.db, NOW, self.lines.append)

    def find(self, client, passengers=1):
        return tracker.find_offers(client, WATCH, "qatar", "business", passengers)

    def test_flight_numbers(self):
        self.assertEqual(tracker.flight_list("QR0010, qr 942"), ["QR10", "QR942"])
        self.assertEqual(tracker.flight_list(["QR100"]), ["QR100"])

    def test_only_exact_flights_and_cabin(self):
        found = self.find(Fake(trip(), trip("QR58, QR942"), trip("QR10, QR654"),
                               trip(Cabin="economy", MileageCost=1)))
        self.assertEqual([(o["flights"], o["points"], o["taxes"]) for o in found],
                         [("QR10 QR942", 1000, 123.45)])

    def test_other_program_ignored(self):
        self.assertEqual(self.find(Fake(trip(), source="alaska")), [])

    def test_seat_count(self):
        self.assertEqual(self.find(Fake(trip()), passengers=2), [])
        self.assertEqual(len(self.find(Fake(trip(RemainingSeats=0)), passengers=2)), 1)

    def test_mixed_cabin_flagged(self):
        self.run_with(Fake(trip(AvailabilitySegments=[{"Cabin": "business"},
                                                      {"Cabin": "economy"}])))
        self.assertIn("MIXED CABIN", "\n".join(self.lines))

    def test_changes(self):
        self.assertEqual(self.run_with(Fake(trip()))[0], [])
        self.assertIn("1,000 -> 900", self.run_with(Fake(trip(points=900)))[0][0])
        self.assertIn("GONE", self.run_with(Fake())[0][0])
        self.assertIn("NEW", self.run_with(Fake(trip()))[0][0])

    def test_failed_check_is_not_reported_as_gone(self):
        self.run_with(Fake(trip()))
        self.assertEqual(self.run_with(Fake(error="HTTP 500")), ([], 1))
        self.assertIn("availability unknown", "\n".join(self.lines))
        self.assertEqual(self.run_with(Fake(trip())), ([], 0))

    def test_untracked_route_is_not_reported_as_no_seats(self):
        self.run_with(Fake(tracked=False))
        self.assertIn("ROUTE NOT TRACKED", "\n".join(self.lines))

    def test_stale(self):
        self.run_with(Fake(trip(UpdatedAt="2026-12-20T10:00:00Z")))
        self.assertIn("STALE", "\n".join(self.lines))

    def test_shipped_config_is_consistent(self):
        config = json.loads((tracker.HERE / "config.example.json").read_text())
        for watch in config["watches"]:
            self.assertLessEqual(set(watch["programs"]), set(config["programs"]))


if __name__ == "__main__":
    unittest.main()
