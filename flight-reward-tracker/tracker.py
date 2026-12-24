#!/usr/bin/env python3
"""Track award seats through the seats.aero cached API. Standard library only.

    SEATS_AERO_API_KEY=... python3 tracker.py
"""
import argparse
import json
import os
import re
import sqlite3
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
API = "https://seats.aero/partnerapi"

SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY, checked_at TEXT, watch TEXT, program TEXT, ok INTEGER, error TEXT);
CREATE TABLE IF NOT EXISTS offers (
  check_id INTEGER REFERENCES checks(id), date TEXT, flights TEXT, points INTEGER,
  taxes REAL, currency TEXT, seats INTEGER, stops INTEGER, departs TEXT, arrives TEXT,
  mixed_cabin INTEGER, feed_updated TEXT);
"""


class ApiError(Exception):
    pass


class SeatsAero:
    def __init__(self, key):
        self.key = key

    def _get(self, path, **params):
        url = f"{API}/{path}"
        if params:
            url += "?" + urllib.parse.urlencode(params)
        request = urllib.request.Request(url, headers={
            "Partner-Authorization": self.key,
            "Accept": "application/json",
            "User-Agent": "flight-reward-tracker/1.0",
        })
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                return json.load(response)
        except urllib.error.HTTPError as e:
            raise ApiError(f"HTTP {e.code}: {e.read(200).decode(errors='replace')}") from e
        except (OSError, ValueError) as e:
            raise ApiError(str(e)) from e

    def search(self, origin, destination, start, end, cabin, program):
        rows, params = [], {}
        while True:
            page = self._get("search", origin_airport=origin, destination_airport=destination,
                             start_date=start, end_date=end, cabins=cabin, sources=program,
                             take=500, **params)
            data = page.get("data") or []
            rows += data
            if not page.get("hasMore") or not data:
                return rows
            params = {"cursor": page["cursor"], "skip": len(rows)}

    def trips(self, availability_id):
        return self._get(f"trips/{availability_id}").get("data") or []


    def routes(self, program):
        """Set of (origin, destination) pairs the feed tracks for a program."""
        return {(r["OriginAirport"], r["DestinationAirport"])
                for r in self._get("routes", source=program)}


def flight_list(value):
    """'QR0010, QR942' or a list -> ['QR10', 'QR942']"""
    parts = value.split(",") if isinstance(value, str) else value
    return [re.sub(r"^([A-Z0-9]{2})0+(?=\d)", r"\1", p.strip().upper().replace(" ", ""))
            for p in parts if p.strip()]


def find_offers(client, watch, program, cabin, passengers):
    day, flex = date.fromisoformat(watch["date"]), timedelta(days=watch.get("flex_days", 0))
    rows = client.search(watch["origin"], watch["destination"], (day - flex).isoformat(),
                         (day + flex).isoformat(), cabin, program)
    wanted = flight_list(watch.get("flights", []))
    offers = {}
    for row in rows:
        # Never trust the server to have applied the program filter.
        if row.get("Source") != program:
            continue
        for trip in client.trips(row["ID"]):
            if trip.get("Cabin") != cabin:
                continue
            flights = flight_list(trip["FlightNumbers"])
            if wanted and flights != wanted:
                continue
            seats = trip.get("RemainingSeats") or 0  # 0 means the program gave no count
            if 0 < seats < passengers:
                continue
            offer = {
                "date": row["Date"][:10], "flights": " ".join(flights),
                "points": trip["MileageCost"], "taxes": (trip.get("TotalTaxes") or 0) / 100,
                "currency": trip.get("TaxesCurrency") or "(currency not given)", "seats": seats,
                "stops": trip.get("Stops"), "departs": trip.get("DepartsAt"),
                "arrives": trip.get("ArrivesAt"),
                "mixed_cabin": int(any(s.get("Cabin") and s["Cabin"] != cabin
                                       for s in trip.get("AvailabilitySegments") or [])),
                "feed_updated": trip.get("UpdatedAt") or row.get("UpdatedAt"),
            }
            key = (offer["date"], offer["flights"])
            if key not in offers or offer["points"] < offers[key]["points"]:
                offers[key] = offer
    return sorted(offers.values(), key=lambda o: (o["mixed_cabin"], o["points"]))


def previous_offers(db, watch, program):
    """Offers from the last successful check, or None if there was none."""
    last = db.execute("SELECT id FROM checks WHERE watch=? AND program=? AND ok=1 "
                      "ORDER BY id DESC LIMIT 1", (watch, program)).fetchone()
    if not last:
        return None
    return [dict(r) for r in db.execute("SELECT * FROM offers WHERE check_id=?", (last["id"],))]


def save(db, now, watch, program, offers, error=None):
    with db:
        check = db.execute("INSERT INTO checks (checked_at, watch, program, ok, error) "
                           "VALUES (?,?,?,?,?)",
                           (now.isoformat(), watch, program, int(error is None), error)).lastrowid
        for offer in offers:
            columns = ["check_id", *offer]
            db.execute(f"INSERT INTO offers ({','.join(columns)}) "
                       f"VALUES ({','.join('?' * len(columns))})", [check, *offer.values()])


def compare(before, after):
    if before is None:
        return []
    old = {(o["date"], o["flights"]): o for o in before}
    new = {(o["date"], o["flights"]): o for o in after}
    changes = [f"NEW {d} {f}: {new[d, f]['points']:,}" for d, f in new.keys() - old.keys()]
    changes += [f"GONE {d} {f}" for d, f in old.keys() - new.keys()]
    changes += [f"PRICE {d} {f}: {old[d, f]['points']:,} -> {new[d, f]['points']:,}"
                for d, f in new.keys() & old.keys()
                if new[d, f]["points"] != old[d, f]["points"]]
    return sorted(changes)


def describe(offer, target, now, stale_hours):
    notes = [f"{offer['seats']} seat(s)" if offer["seats"] else "seat count unknown"]
    if offer["date"] != target:
        notes.append("NOT your date")
    if offer["mixed_cabin"]:
        notes.append("MIXED CABIN")
    if offer["feed_updated"]:
        seen = datetime.fromisoformat(offer["feed_updated"])
        if seen.tzinfo is None:
            seen = seen.replace(tzinfo=timezone.utc)
        age = (now - seen).total_seconds() / 3600
        notes.append(f"seen {age:.0f}h ago" + (" - STALE" if age > stale_hours else ""))
    return (f"    {offer['date']}  {offer['flights']:<22} {offer['points']:>8,} pts + "
            f"{offer['taxes']:.2f} {offer['currency']}  [{', '.join(notes)}]")


def run(config, client, db, now, out=print):
    """Check every watch. Returns (changes, failures)."""
    all_changes, failures, tracked = [], 0, {}
    for watch in config["watches"]:
        pinned = " on " + " + ".join(flight_list(watch["flights"])) if watch.get("flights") else ""
        out(f"\n{watch['id']}: {watch['origin']}-{watch['destination']} {watch['date']}{pinned}")
        for program in watch["programs"]:
            info = config["programs"][program]
            out(f"  {info['label']}" + (f" ({info['note']})" if info.get("note") else ""))
            try:
                if program not in tracked:
                    tracked[program] = client.routes(program)
                offers = find_offers(client, watch, program, config["cabin"], config["passengers"])
            except ApiError as e:
                failures += 1
                save(db, now, watch["id"], program, [], str(e))
                out(f"    CHECK FAILED, availability unknown: {e}")
                continue
            changes = compare(previous_offers(db, watch["id"], program), offers)
            save(db, now, watch["id"], program, offers)
            for offer in offers:
                out(describe(offer, watch["date"], now, config["stale_after_hours"]))
            if not offers and (watch["origin"], watch["destination"]) not in tracked[program]:
                out("    ROUTE NOT TRACKED by the feed: check it by hand")
            elif not offers:
                out("    nothing in the feed (not proof that no seat exists)")
            all_changes += [f"{watch['id']} / {info['label']}: {c}" for c in changes]
    out("\nChanges since the last successful check:")
    for change in all_changes or ["none"]:
        out(f"  {change}")
    return all_changes, failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", default=HERE / "config.json")
    parser.add_argument("--db", default=HERE / "history.db")
    args = parser.parse_args()
    if not Path(args.config).exists():
        sys.exit("Copy config.example.json to config.json and enter your trip.")
    key = os.environ.get("SEATS_AERO_API_KEY")
    if not key:
        sys.exit("Set SEATS_AERO_API_KEY (seats.aero Pro > Settings > API).")
    db = sqlite3.connect(args.db)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    config = json.loads(Path(args.config).read_text())
    _, failures = run(config, SeatsAero(key), db, datetime.now(timezone.utc))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
