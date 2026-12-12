"""Luxury hotel price tracker: store price observations, detect >= N% drops.

A "drop" is always measured for the SAME hotel and the SAME stay dates, against
the median of that stay's own recent price history. Comparing different stay
dates (a Saturday in July vs a Tuesday in January) or trusting a site's
strike-through "was" price would produce mostly fake deals.
"""
from __future__ import annotations

import json
import sqlite3
import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    id            INTEGER PRIMARY KEY,
    observed_at   TEXT NOT NULL,          -- ISO-8601 UTC
    source        TEXT NOT NULL,
    hotel_id      TEXT NOT NULL,
    hotel_name    TEXT NOT NULL,
    destination   TEXT NOT NULL,
    star_rating   REAL,
    guest_rating  REAL,
    check_in      TEXT NOT NULL,
    check_out     TEXT NOT NULL,
    adults        INTEGER,
    nightly_price REAL NOT NULL,          -- per room per night, with fees
    total_price   REAL,                   -- whole stay incl. taxes
    strikeout     REAL,                   -- site's claimed "was" price (not trusted)
    currency      TEXT NOT NULL,
    url           TEXT,
    UNIQUE (source, hotel_id, check_in, check_out, adults, observed_at)
);
CREATE INDEX IF NOT EXISTS ix_obs_stay
    ON observations (source, hotel_id, check_in, check_out, adults, observed_at);

CREATE TABLE IF NOT EXISTS alerts (
    id            INTEGER PRIMARY KEY,
    created_at    TEXT NOT NULL,
    hotel_id      TEXT NOT NULL,
    hotel_name    TEXT NOT NULL,
    destination   TEXT NOT NULL,
    check_in      TEXT NOT NULL,
    check_out     TEXT NOT NULL,
    adults        INTEGER,
    baseline      REAL NOT NULL,
    price         REAL NOT NULL,
    drop_pct      REAL NOT NULL,
    currency      TEXT NOT NULL,
    url           TEXT
);
"""


@dataclass
class Alert:
    hotel_id: str
    hotel_name: str
    destination: str
    check_in: str
    check_out: str
    adults: int
    baseline: float
    price: float
    drop_pct: float
    currency: str
    url: str | None
    history_points: int


def load_config(path: str | Path) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def connect(db_path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


# --------------------------------------------------------------------------- planning

def checkin_dates(cfg: dict, today: date | None = None) -> list[date]:
    """Fixed stay dates (e.g. every Friday for the next N weeks).

    Dates are anchored to weekdays so the same stay is re-checked on every run
    until it passes, building a price history for that exact stay.
    """
    today = today or date.today()
    wanted = {WEEKDAYS.index(d.lower()) for d in cfg.get("checkin_weekdays", ["friday"])}
    horizon = today + timedelta(weeks=cfg.get("weeks_ahead", 8))
    out = []
    d = today + timedelta(days=1)
    while d <= horizon:
        if d.weekday() in wanted:
            out.append(d)
        d += timedelta(days=1)
    for extra in cfg.get("extra_checkin_dates", []):
        e = date.fromisoformat(extra)
        if e > today:
            out.append(e)
    return sorted(set(out))


def plan(cfg: dict, today: date | None = None) -> list[dict]:
    """One search per destination x check-in date.

    A destination may override the default search filters via "search", e.g.
    {"star_ratings": [4, 5], "property_themes": null, "sort_type": "MOST_EXPENSIVE"}.
    A null value drops that filter. "query" overrides the place searched while
    "name" stays the label stored with each price (so history is continuous).
    """
    nights = cfg.get("stay_nights", 1)
    defaults = {"star_ratings": [5], "property_themes": ["LUXURY_PROPERTY"]}
    out = []
    for dest in cfg["destinations"]:
        filters = {**defaults, **dest.get("search", {})}
        filters = {k: v for k, v in filters.items() if v is not None}
        for ci in checkin_dates(cfg, today):
            entry = {
                "destination": dest["name"],
                "check_in_date": ci.isoformat(),
                "check_out_date": (ci + timedelta(days=nights)).isoformat(),
                "adult_count": cfg.get("adults", 2),
                **filters,
            }
            if dest.get("query"):
                entry["search_destination"] = dest["query"]
            out.append(entry)
    return out


# --------------------------------------------------------------------------- ingest

def parse_expedia(payload: dict, destination: str, min_star: float) -> list[dict]:
    """Normalise one Expedia `search_hotels` response into observation rows."""
    adults = sum(o.get("adults", 0) for o in payload.get("occupants", [])) or None
    rows = []
    for h in payload.get("data", []):
        star = float(h.get("star_rating") or 0)
        price = h.get("avg_nightly_rate_with_fees") or h.get("avg_nightly_price")
        if star < min_star or not price:
            continue
        rows.append({
            "source": "expedia",
            "hotel_id": str(h["hotel_id"]),
            "hotel_name": h["hotel_name"],
            "destination": destination,
            "star_rating": star,
            "guest_rating": float(h["guest_rating"]) if h.get("guest_rating") else None,
            "check_in": h["checkin_date"],
            "check_out": h["checkout_date"],
            "adults": adults,
            "nightly_price": float(price),
            "total_price": h.get("total_price"),
            "strikeout": h.get("total_strikeout_price"),
            "currency": h.get("currency", "USD"),
            "url": (h.get("url") or "").split("&mcpRequestId")[0]
                   or f"https://www.expedia.com/.h{h['hotel_id']}.Hotel-Information"
                      f"?chkin={h['checkin_date']}&chkout={h['checkout_date']}&rm1=a{adults or 2}",
        })
    return rows


def ingest_snapshot(conn: sqlite3.Connection, snapshot: dict, min_star: float) -> int:
    """Snapshot format: {"observed_at": ISO, "results": [{"destination": str, "response": {...}}]}"""
    observed_at = snapshot.get("observed_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    n = 0
    for item in snapshot["results"]:
        for row in parse_expedia(item["response"], item["destination"], min_star):
            row["observed_at"] = observed_at
            cols = ", ".join(row)
            marks = ", ".join(f":{k}" for k in row)
            cur = conn.execute(f"INSERT OR IGNORE INTO observations ({cols}) VALUES ({marks})", row)
            n += cur.rowcount
    conn.commit()
    return n


# --------------------------------------------------------------------------- detection

def detect_drops(conn: sqlite3.Connection, cfg: dict, now: datetime | None = None) -> list[Alert]:
    """For each (hotel, stay) take the latest price and compare it with the median
    of the prior `baseline_window_days` of observations for that same stay."""
    now = now or datetime.now(timezone.utc)
    threshold = cfg.get("drop_threshold", 0.40)
    window = timedelta(days=cfg.get("baseline_window_days", 30))
    min_history = cfg.get("min_history", 3)
    today = now.date().isoformat()

    stays = conn.execute(
        """SELECT DISTINCT source, hotel_id, check_in, check_out, adults, currency
           FROM observations WHERE check_in > ?""",
        (today,),
    ).fetchall()

    alerts: list[Alert] = []
    for s in stays:
        obs = conn.execute(
            """SELECT * FROM observations
               WHERE source=? AND hotel_id=? AND check_in=? AND check_out=?
                 AND adults IS ? AND currency=?
               ORDER BY observed_at""",
            tuple(s),
        ).fetchall()
        latest = obs[-1]
        cutoff = (datetime.fromisoformat(latest["observed_at"]) - window).isoformat()
        prior = [o["nightly_price"] for o in obs[:-1] if o["observed_at"] >= cutoff]
        if len(prior) < min_history:
            continue
        baseline = statistics.median(prior)
        drop = 1 - latest["nightly_price"] / baseline
        if drop >= threshold:
            alerts.append(Alert(
                hotel_id=latest["hotel_id"], hotel_name=latest["hotel_name"],
                destination=latest["destination"], check_in=latest["check_in"],
                check_out=latest["check_out"], adults=latest["adults"],
                baseline=round(baseline, 2), price=latest["nightly_price"],
                drop_pct=round(drop * 100, 1), currency=latest["currency"],
                url=latest["url"], history_points=len(prior),
            ))
    return sorted(alerts, key=lambda a: -a.drop_pct)


def new_alerts(conn: sqlite3.Connection, alerts: list[Alert], cfg: dict) -> list[Alert]:
    """Suppress repeats: re-alert a stay only if it dropped a further `realert_step`."""
    step = cfg.get("realert_step", 0.05) * 100
    fresh = []
    for a in alerts:
        prev = conn.execute(
            """SELECT MAX(drop_pct) FROM alerts
               WHERE hotel_id=? AND check_in=? AND check_out=? AND adults IS ?""",
            (a.hotel_id, a.check_in, a.check_out, a.adults),
        ).fetchone()[0]
        if prev is None or a.drop_pct >= prev + step:
            fresh.append(a)
            conn.execute(
                """INSERT INTO alerts (created_at, hotel_id, hotel_name, destination, check_in,
                   check_out, adults, baseline, price, drop_pct, currency, url)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                (datetime.now(timezone.utc).isoformat(timespec="seconds"), a.hotel_id,
                 a.hotel_name, a.destination, a.check_in, a.check_out, a.adults,
                 a.baseline, a.price, a.drop_pct, a.currency, a.url),
            )
    conn.commit()
    return fresh


def render_markdown(alerts: list[Alert], threshold: float) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    if not alerts:
        return f"# Hotel price drops\n\n_{stamp}_ — no stays down {threshold:.0%} or more.\n"
    lines = [
        "# Hotel price drops",
        "",
        f"_{stamp}_ — {len(alerts)} stay(s) down {threshold:.0%}+ vs their own recent median.",
        "",
        "| Drop | Hotel | Where | Stay | Now / night | Usual / night | Link |",
        "|---:|---|---|---|---:|---:|---|",
    ]
    for a in alerts:
        link = f"[book]({a.url})" if a.url else ""
        lines.append(
            f"| **-{a.drop_pct:.0f}%** | {a.hotel_name} | {a.destination.split(',')[0]} | "
            f"{a.check_in} → {a.check_out} | {a.currency} {a.price:,.0f} | "
            f"{a.currency} {a.baseline:,.0f} | {link} |"
        )
    return "\n".join(lines) + "\n"


def summary(conn: sqlite3.Connection) -> dict:
    r = conn.execute(
        """SELECT COUNT(*) n, COUNT(DISTINCT hotel_id) hotels,
                  COUNT(DISTINCT hotel_id || check_in) stays,
                  COUNT(DISTINCT observed_at) runs,
                  MIN(observed_at) first, MAX(observed_at) last
           FROM observations"""
    ).fetchone()
    return dict(r)
