"""Print today's searches as JSON, from the rolling schedule in watchlist.json.

Usage:
    python plan_searches.py [YYYY-MM-DD]

Each search departs between min_days_ahead and max_days_ahead days from today,
one every step_days, moved forward to depart_weekday, and returns trip_nights
later. Its window is the departure month, which is what check_deals.py groups
the baseline by, so prices keep accumulating as the dates roll forward.
"""
import json
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).parent


def departures(today, sched):
    out, offset = [], sched["min_days_ahead"]
    while offset <= sched["max_days_ahead"]:
        d = today + timedelta(days=offset)
        d += timedelta(days=(sched["depart_weekday"] - d.weekday()) % 7)
        if not out or d != out[-1]:
            out.append(d)
        offset += sched["step_days"]
    return out


def main(today):
    cfg = json.loads((ROOT / "watchlist.json").read_text())
    sched = cfg["schedule"]
    searches = []
    for dep in departures(today, sched):
        ret = dep + timedelta(days=sched["trip_nights"])
        for d in cfg["destinations"]:
            stops = d.get("max_stops", 0)
            s = {"dest": d["code"], "query": d["query"], "window": dep.strftime("%Y-%m"),
                 "depart": dep.isoformat(), "return": ret.isoformat(),
                 "number_of_stops": stops, "limit": 10 if stops else cfg["results_per_search"]}
            if d.get("airline_code"):
                s["airline_code"] = d["airline_code"]
            searches.append(s)
    print(json.dumps(searches, indent=1))


if __name__ == "__main__":
    main(date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else date.today())
