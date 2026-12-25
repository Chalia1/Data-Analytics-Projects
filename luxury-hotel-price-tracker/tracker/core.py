"""Luxury hotel price tracker: plan searches, read snapshots, find real price drops.

A "drop" is always the SAME hotel on the SAME night against the median of that
night's own earlier prices. A site's strike-through "was" price is never used.

data/snapshots/*.json is the only stored state. Everything else, past alerts
included, is worked out from it each time, so a run can be repeated safely.
"""
from __future__ import annotations

import json
import statistics
import urllib.request
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
BOC_URL = "https://www.bankofcanada.ca/valet/observations/FXUSDCAD/json?recent=1"
DEFAULT_SEARCH = {"star_ratings": [4, 5], "property_themes": ["LUXURY_PROPERTY"], "limit": 20}


@dataclass(frozen=True)
class Price:
    day: str            # Toronto calendar day of the check
    hotel_id: str
    hotel: str
    place: str          # city label from config
    stars: float
    guests: float | None
    check_in: str
    check_out: str
    nightly: float      # before tax
    total: float        # what you pay for the stay, taxes and fees included
    currency: str
    adults: int = 2

    @property
    def stay(self) -> tuple:
        return (self.hotel_id, self.check_in, self.check_out, self.adults, self.currency)

    @property
    def url(self) -> str:
        return (f"https://www.expedia.com/.h{self.hotel_id}.Hotel-Information"
                f"?chkin={self.check_in}&chkout={self.check_out}&rm1=a{self.adults}")


@dataclass
class Drop:
    price: Price
    usual: float                 # median of earlier checks of this stay
    pct: float                   # share below usual, 0.42 = 42%
    checks: int                  # earlier checks behind `usual`
    lowest: float                # lowest earlier price
    better_night: Price | None   # same hotel, another night in the plan, lower price today


@dataclass
class Run:
    day: str
    prices: list[Price]
    counts: dict[str, int]                       # place -> hotels found
    warnings: list[str] = field(default_factory=list)


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


# --------------------------------------------------------------------------- planning

def checkin_dates(cfg: dict, today: date | None = None) -> list[date]:
    """Fixed weekdays for the next N weeks, so each stay is re-checked until it passes."""
    today = today or date.today()
    wanted = {WEEKDAYS.index(d.lower()) for d in cfg.get("checkin_weekdays", ["friday"])}
    days = (today + timedelta(days=i) for i in range(1, 7 * cfg.get("weeks_ahead", 6) + 1))
    out = {d for d in days if d.weekday() in wanted}
    out |= {e for e in map(date.fromisoformat, cfg.get("extra_checkin_dates", [])) if e > today}
    return sorted(out)


def plan(cfg: dict, today: date | None = None) -> list[dict]:
    """One search per city and night. Send every field to Expedia exactly as printed.

    A destination may override filters under "search" (null drops one) and the
    place searched under "query"; "name" stays the label prices are kept under.
    """
    out = []
    for dest in cfg["destinations"]:
        filters = {**cfg.get("search", DEFAULT_SEARCH), **dest.get("search", {})}
        for ci in checkin_dates(cfg, today):
            entry = {
                "destination": dest["name"],
                "check_in_date": ci.isoformat(),
                "check_out_date": (ci + timedelta(days=cfg.get("stay_nights", 1))).isoformat(),
                "adult_count": cfg.get("adults", 2),
                **{k: v for k, v in filters.items() if v is not None},
            }
            if dest.get("query"):
                entry["search_destination"] = dest["query"]
            out.append(entry)
    return out


# --------------------------------------------------------------------------- reading

def toronto_day(observed_at: str) -> str:
    """Close enough for a daily job: UTC minus 5 hours."""
    return (datetime.fromisoformat(observed_at) - timedelta(hours=5)).date().isoformat()


def read_snapshot(snap: dict, cfg: dict) -> Run:
    day = toronto_day(snap["observed_at"])
    excluded = cfg.get("exclude_hotel_ids", {})
    prices, warnings = [], []
    counts: dict[str, set] = {}
    ignored = defaultdict(list)
    for item in snap["results"]:
        place, reply = item["destination"], item["response"]
        found = counts.setdefault(place, set())
        rows = reply.get("data") or []
        adults = sum(o.get("adults", 0) for o in reply.get("occupants", [])) or cfg.get("adults", 2)
        rated = [float(h["star_rating"]) for h in rows if h.get("star_rating")]
        if rated and sum(s < 4 for s in rated) > len(rated) / 2:
            ignored[place].append(nice_day(rows[0]["checkin_date"]))
        for h in rows:
            stars = float(h.get("star_rating") or 0)
            nightly = h.get("avg_nightly_rate_with_fees")
            if (stars < cfg.get("min_star_rating", 4.5) or not nightly
                    or str(h["hotel_id"]) in excluded
                    or h.get("guest_review_count", 10**6) < cfg.get("min_reviews", 0)):
                continue
            found.add(str(h["hotel_id"]))
            prices.append(Price(
                day=day, hotel_id=str(h["hotel_id"]), hotel=h["hotel_name"].strip(), place=place,
                stars=stars, guests=float(h["guest_rating"]) if h.get("guest_rating") else None,
                check_in=h["checkin_date"], check_out=h["checkout_date"], nightly=float(nightly),
                total=float(h.get("total_price") or nightly), currency=h.get("currency", "USD"),
                adults=adults))
    for place, nights in ignored.items():
        warnings.append(f"{short(place)}, {', '.join(nights)}: Expedia ignored the star filter, "
                        "which it does when nothing matches.")
    for m in snap.get("missing", []):
        warnings.append(f"{short(m['destination'])}, {nice_day(m['check_in_date'])}: search failed.")
    return Run(day, prices, {k: len(v) for k, v in counts.items()}, warnings)


def load_runs(folder: str | Path, cfg: dict) -> list[Run]:
    """One run per day, oldest first. A second check on the same day replaces the first."""
    by_day: dict[str, Run] = {}
    for f in sorted(Path(folder).glob("*.json")):
        with open(f, encoding="utf-8") as fh:
            run = read_snapshot(json.load(fh), cfg)
        by_day[run.day] = run
    runs = [by_day[d] for d in sorted(by_day)]
    for i, run in enumerate(runs):
        run.warnings += coverage_warnings(runs[max(0, i - 7):i], run)
    return runs


def coverage_warnings(before: list[Run], run: Run) -> list[str]:
    """Catch hotels vanishing without an error, as they did on Dec 22, 2026."""
    out = []
    for place, now in run.counts.items():
        past = [r.counts[place] for r in before if place in r.counts]
        if len(past) < 3:
            continue
        usual = statistics.median(past)
        if (usual >= 3 and now <= usual * 0.6) or (usual >= 1 and now == 0):
            out.append(f"{short(place)}: only {now} luxury hotel{'s' * (now != 1)} came back, "
                       f"usually {usual:.0f}. Prices there may be missing deals.")
    return out


# --------------------------------------------------------------------------- detection

def drops_on(runs: list[Run], i: int, cfg: dict) -> list[Drop]:
    """Every stay priced in run i that has enough earlier checks, biggest drop first.

    Only prices from that run count, so a hotel Expedia left out can't raise an
    alert on an old price.
    """
    run = runs[i]
    cutoff = (date.fromisoformat(run.day) - timedelta(days=cfg.get("baseline_window_days", 30))).isoformat()
    earlier = defaultdict(list)
    for r in runs[:i]:
        if r.day >= cutoff:
            for stay, p in {p.stay: p for p in r.prices}.items():
                earlier[stay].append(p.total)
    today = {p.stay: p for p in run.prices if p.check_in > run.day}
    nights = defaultdict(list)
    for p in today.values():
        nights[p.hotel_id].append(p)
    out = []
    for stay, p in today.items():
        past = earlier[stay]
        if len(past) < cfg.get("min_history", 3):
            continue
        usual = statistics.median(past)
        cheapest = min(nights[p.hotel_id], key=lambda q: q.total)
        out.append(Drop(p, usual, 1 - p.total / usual, len(past), min(past),
                        cheapest if cheapest.total < p.total else None))
    return sorted(out, key=lambda d: -d.pct)


def alert_history(runs: list[Run], cfg: dict) -> list[Drop]:
    """Replay every run. A stay alerts again only if it falls `realert_step` further."""
    threshold, step = cfg.get("drop_threshold", 0.4), cfg.get("realert_step", 0.05)
    worst: dict[tuple, float] = {}
    alerts = []
    for i in range(len(runs)):
        for d in drops_on(runs, i, cfg):
            if d.pct >= threshold and d.pct >= worst.get(d.price.stay, -1) + step:
                worst[d.price.stay] = d.pct
                alerts.append(d)
    return alerts


def still_on(runs: list[Run], alerts: list[Drop], cfg: dict) -> list[tuple[Drop, Price]]:
    """Earlier alerts whose price is still well under the usual price they were raised on.

    The usual price drifts down while a deal lasts, so without this a deal that
    holds for a week would drop out of sight.
    """
    latest = {p.stay: p for p in runs[-1].prices if p.check_in > runs[-1].day}
    out = {}
    for a in alerts:
        now = latest.get(a.price.stay)
        if a.price.day < runs[-1].day and now and now.total <= a.usual * (1 - cfg.get("still_on", 0.25)):
            out[now.stay] = (a, now)
    return list(out.values())


# --------------------------------------------------------------------------- money and words

def usd_to_cad(cfg: dict) -> tuple[float, str]:
    """Bank of Canada's latest rate, or the one saved in config.json."""
    try:
        with urllib.request.urlopen(BOC_URL, timeout=8) as r:
            obs = json.load(r)["observations"][-1]
        return float(obs["FXUSDCAD"]["v"]), obs["d"]
    except Exception:  # host blocked or down: any failure means "use the saved rate"
        saved = cfg["usd_to_cad"]
        return float(saved["rate"]), saved["date"]


def short(place: str) -> str:
    return place.split(",")[0]


def nice_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d:%b} {d.day}"
