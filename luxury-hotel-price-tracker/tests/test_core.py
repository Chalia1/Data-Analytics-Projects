import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path

from tracker import core, report
from tracker.harvest import harvest

PLACE = "Toronto, Ontario, Canada"
CFG = {
    "drop_threshold": 0.40, "min_star_rating": 4.5, "baseline_window_days": 30, "min_history": 3,
    "realert_step": 0.05, "adults": 2, "stay_nights": 1, "checkin_weekdays": ["Friday"], "weeks_ahead": 4,
    "good_price": 0.2, "still_on": 0.25, "min_reviews": 50, "exclude_hotel_ids": {"99": "rental"},
    "usd_to_cad": {"rate": 1.4, "date": "2026-12-04"}, "destinations": [{"name": PLACE}],
}


def hotel(price, id="1", night="2027-01-15", stars="5.0", **extra):
    return {"hotel_id": id, "hotel_name": f"Hotel {id}", "star_rating": stars, "guest_rating": "9.5",
            "avg_nightly_rate_with_fees": price / 1.2, "total_price": price, "checkin_date": night,
            "checkout_date": (date.fromisoformat(night) + timedelta(days=1)).isoformat(), "currency": "USD", **extra}


def runs(*days, cfg=CFG):
    """Each argument is the list of hotels one day's check returned."""
    with tempfile.TemporaryDirectory() as tmp:
        for i, rows in enumerate(days):
            snap = {"observed_at": f"2026-12-{i + 1:02}T13:00:00+00:00", "results": [
                {"destination": PLACE, "response": {"occupants": [{"adults": 2}], "data": rows}}]}
            Path(tmp, f"{i:02}.json").write_text(json.dumps(snap))
        return core.load_runs(tmp, cfg)


def prices(*totals, **kw):
    return runs(*[[hotel(t, **kw)] for t in totals])


def alerts(r):
    return [(a.price.day, round(a.pct, 2)) for a in core.alert_history(r, CFG)]


class Plan(unittest.TestCase):
    def test_fixed_weekdays(self):
        days = core.checkin_dates(CFG, date(2026, 12, 5))
        self.assertEqual([d.isoformat() for d in days], ["2026-12-11", "2026-12-18", "2026-12-25", "2027-01-01"])

    def test_default_search_asks_for_4_and_5_stars(self):
        self.assertEqual(core.plan(CFG, date(2026, 12, 5))[0]["star_ratings"], [4, 5])

    def test_city_overrides(self):
        cfg = {**CFG, "destinations": [{"name": "Muskoka", "query": "Minett", "search": {"property_themes": None}}]}
        e = core.plan(cfg, date(2026, 12, 5))[0]
        self.assertEqual((e["destination"], e["search_destination"]), ("Muskoka", "Minett"))
        self.assertNotIn("property_themes", e)


class Drops(unittest.TestCase):
    def test_alerts_at_40_percent(self):
        self.assertEqual(alerts(prices(500, 520, 480, 290)), [("2026-12-04", 0.42)])

    def test_no_alert_at_39_percent(self):
        self.assertEqual(alerts(prices(500, 500, 500, 305)), [])

    def test_one_day_spike_is_not_a_drop(self):
        self.assertEqual(alerts(prices(300, 310, 1200, 300, 290)), [])

    def test_needs_three_earlier_days(self):
        self.assertEqual(alerts(prices(500, 500, 200)), [])

    def test_other_nights_are_never_the_baseline(self):
        r = runs(*[[hotel(600)]] * 3, [hotel(600), hotel(200, night="2027-01-22")])
        self.assertEqual(alerts(r), [])

    def test_repeats_only_when_it_falls_further(self):
        self.assertEqual(alerts(prices(500, 500, 500, 290, 288, 250)), [("2026-12-04", 0.42), ("2026-12-06", 0.5)])

    def test_old_price_cannot_alert_when_hotel_is_missing_today(self):
        r = runs([hotel(500)], [hotel(500)], [hotel(500)], [hotel(290)], [hotel(400, id="2")])
        self.assertEqual([d.price.hotel_id for d in core.drops_on(r, 4, CFG)], [])

    def test_uses_what_you_pay_not_the_nightly_teaser(self):
        cheap_teaser = hotel(500) | {"avg_nightly_rate_with_fees": 100}
        self.assertEqual(alerts(runs(*[[hotel(500)]] * 3, [cheap_teaser])), [])

    def test_points_to_a_cheaper_night(self):
        r = runs(*[[hotel(500), hotel(250, night="2027-01-22")]] * 3, [hotel(290), hotel(250, night="2027-01-22")])
        self.assertEqual(core.alert_history(r, CFG)[0].better_night.check_in, "2027-01-22")

    def test_long_deal_stays_listed(self):
        r = prices(500, 500, 500, 290, 290, 290, 290, 290, 290)
        self.assertLess(core.drops_on(r, 8, CFG)[0].pct, 0.01)      # the usual price has caught up
        self.assertEqual(len(core.still_on(r, core.alert_history(r, CFG), CFG)), 1)


class Reading(unittest.TestCase):
    def test_keeps_real_luxury_hotels_only(self):
        r = runs([hotel(1, id="1"), hotel(1, id="2", stars="4.0"), hotel(1, id="3", guest_review_count=12),
                  hotel(1, id="99"), {k: v for k, v in hotel(1, id="5").items() if k != "star_rating"}])
        self.assertEqual([p.hotel_id for p in r[0].prices], ["1"])

    def test_second_check_same_day_replaces_the_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            for hour, price in ((13, 500), (21, 450)):
                Path(tmp, f"{hour}.json").write_text(json.dumps({
                    "observed_at": f"2026-12-01T{hour}:00:00+00:00", "results": [
                        {"destination": PLACE, "response": {"data": [hotel(price)]}}]}))
            r = core.load_runs(tmp, CFG)
        self.assertEqual([p.total for p in r[0].prices], [450])

    def test_warns_when_hotels_vanish(self):
        full = [hotel(500, id=str(i)) for i in range(4)]
        self.assertIn("only 1 luxury hotel came back, usually 4", runs(full, full, full, full[:1])[3].warnings[0])

    def test_warns_when_star_filter_is_ignored(self):
        self.assertIn("ignored the star filter", runs([hotel(1, stars="3.0"), hotel(1, id="2", stars="2.0")])[0].warnings[0])


class Harvest(unittest.TestCase):
    def log(self, *calls):
        events = []
        for i, (query, reply) in enumerate(calls):
            for kind, block in (
                ("assistant", {"type": "tool_use", "id": f"t{i}", "name": "mcp__Expedia__search_hotels", "input": query}),
                ("user", {"type": "tool_result", "tool_use_id": f"t{i}", "content": json.dumps(reply)})):
                events.append({"created_at": f"2026-12-05T13:0{i}:00.5Z",
                               kind: {"internal_anthropic_catchall": {"message": {"content": [block]}}}})
        f = Path(self.tmp.name, "log.txt")
        f.write_text("header text\n" + json.dumps({"ccr": {"data": events}}) + "\nfooter")
        return [f]

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.plan = core.plan(CFG, date(2026, 12, 5))

    def test_copies_prices_exactly_and_lists_missing(self):
        reply = {"occupants": [{"adults": 2}], "data": [hotel(512.34, night="2026-12-11")]}
        snap, missing = harvest(self.log((self.plan[0], reply)), self.plan)
        self.assertEqual(snap["results"][0]["response"]["data"][0]["total_price"], 512.34)
        self.assertEqual(len(missing), 3)

    def test_ignores_other_filters_and_second_pages(self):
        good = {"occupants": [{"adults": 2}], "data": [hotel(500, night="2026-12-11")]}
        bad = {"occupants": [{"adults": 2}], "data": [hotel(1, night="2026-12-11")]}
        logs = self.log((self.plan[0], good), ({**self.plan[0], "star_ratings": [5]}, bad), ({**self.plan[0], "offset": 20}, bad))
        snap, _ = harvest(logs, self.plan)
        self.assertEqual(snap["results"][0]["response"]["data"][0]["total_price"], 500)


class Output(unittest.TestCase):
    def test_prices_are_canadian_and_page_data_is_escaped(self):
        r = prices(500, 500, 500, 290)
        r[-1].prices[0] = core.Price(**{**r[-1].prices[0].__dict__, "hotel": "</script><b>x"})
        built = report.build(r, CFG, (1.4, "2026-12-04"))
        self.assertIn("C$406, 42% under its usual C$700", report.markdown(built))
        self.assertNotIn("</script><b>", report.html(built))
        self.assertEqual(len(built["new"]), 1)


if __name__ == "__main__":
    unittest.main()
