import unittest
from datetime import date, datetime, timedelta, timezone

from tracker import core

CFG = {
    "drop_threshold": 0.40, "min_star_rating": 4.5, "baseline_window_days": 30,
    "min_history": 3, "realert_step": 0.05, "adults": 2, "stay_nights": 1,
    "checkin_weekdays": ["Friday"], "weeks_ahead": 4,
    "destinations": [{"name": "Toronto, Ontario, Canada"}],
}
NOW = datetime(2026, 12, 5, 12, tzinfo=timezone.utc)


def response(price, star="5.0", hotel_id="1", check_in="2027-01-15"):
    return {
        "occupants": [{"adults": 2}],
        "data": [{
            "hotel_id": hotel_id, "hotel_name": f"Hotel {hotel_id}", "star_rating": star,
            "guest_rating": "9.5", "avg_nightly_rate_with_fees": price, "total_price": price * 1.2,
            "checkin_date": check_in, "checkout_date": "2027-01-16", "currency": "USD",
            "url": "https://example.test/h?x=1&mcpRequestId=abc",
        }],
    }


def feed(conn, prices, **kw):
    for i, p in enumerate(prices):
        ts = (NOW - timedelta(days=len(prices) - 1 - i)).isoformat()
        core.ingest_snapshot(conn, {"observed_at": ts, "results": [
            {"destination": "Toronto, Ontario, Canada", "response": response(p, **kw)}]}, 4.5)


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.conn = core.connect(":memory:")

    def test_plan_uses_fixed_weekday_stays(self):
        dates = core.checkin_dates(CFG, today=date(2026, 12, 5))  # a Saturday
        self.assertEqual([d.isoformat() for d in dates],
                         ["2026-12-11", "2026-12-18", "2026-12-25", "2027-01-01"])
        self.assertEqual(len(core.plan(CFG, today=date(2026, 12, 5))), 4)

    def test_destination_search_overrides(self):
        cfg = dict(CFG, destinations=[
            {"name": "Muskoka", "query": "Minett, Ontario, Canada",
             "search": {"star_ratings": [4, 5], "property_themes": None, "sort_type": "MOST_EXPENSIVE"}}])
        e = core.plan(cfg, today=date(2026, 12, 5))[0]
        self.assertEqual(e["destination"], "Muskoka")
        self.assertEqual(e["search_destination"], "Minett, Ontario, Canada")
        self.assertEqual(e["star_ratings"], [4, 5])
        self.assertEqual(e["sort_type"], "MOST_EXPENSIVE")
        self.assertNotIn("property_themes", e)

    def test_filters_below_luxury_star_rating(self):
        feed(self.conn, [400], star="4.0")
        self.assertEqual(core.summary(self.conn)["n"], 0)

    def test_strips_tracking_param_from_url(self):
        feed(self.conn, [400])
        url = self.conn.execute("SELECT url FROM observations").fetchone()[0]
        self.assertEqual(url, "https://example.test/h?x=1")

    def test_alerts_on_40pct_drop_vs_median(self):
        feed(self.conn, [500, 520, 480, 290])        # median 500 -> 42% drop
        alerts = core.detect_drops(self.conn, CFG, now=NOW)
        self.assertEqual(len(alerts), 1)
        self.assertAlmostEqual(alerts[0].drop_pct, 42.0)

    def test_no_alert_on_39pct_drop(self):
        feed(self.conn, [500, 500, 500, 305])
        self.assertEqual(core.detect_drops(self.conn, CFG, now=NOW), [])

    def test_single_spike_does_not_fake_a_drop(self):
        feed(self.conn, [300, 310, 1200, 300, 290])  # median ignores the 1200 spike
        self.assertEqual(core.detect_drops(self.conn, CFG, now=NOW), [])

    def test_needs_min_history(self):
        feed(self.conn, [500, 200])
        self.assertEqual(core.detect_drops(self.conn, CFG, now=NOW), [])

    def test_different_stays_are_not_compared(self):
        feed(self.conn, [600, 600, 600], check_in="2027-01-15")
        feed(self.conn, [200], check_in="2027-01-22")
        self.assertEqual(core.detect_drops(self.conn, CFG, now=NOW), [])

    def test_dedupes_repeat_alerts(self):
        feed(self.conn, [500, 500, 500, 290])
        first = core.new_alerts(self.conn, core.detect_drops(self.conn, CFG, now=NOW), CFG)
        again = core.new_alerts(self.conn, core.detect_drops(self.conn, CFG, now=NOW), CFG)
        self.assertEqual((len(first), len(again)), (1, 0))


if __name__ == "__main__":
    unittest.main()
