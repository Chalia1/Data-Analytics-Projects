"""Turn the latest run into a short phone message and a one-page HTML view, in CAD."""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from . import core

TEMPLATE = Path(__file__).with_name("page.html")


def build(runs: list[core.Run], cfg: dict, fx: tuple[float, str]) -> dict:
    """Everything both outputs need, with money already in whole Canadian dollars."""
    rate, rate_day = fx
    cad = lambda usd: round(usd * rate)
    last = len(runs) - 1
    run = runs[last]
    drops = core.drops_on(runs, last, cfg)
    alerts = core.alert_history(runs, cfg)
    by_stay = {d.price.stay: d for d in drops}
    history = defaultdict(list)
    for r in runs:
        for stay, p in {p.stay: p for p in r.prices}.items():
            history[stay].append([r.day[5:], cad(p.total)])

    def drop(d: core.Drop) -> dict:
        b = d.better_night
        return {"hotel": d.price.hotel, "place": core.short(d.price.place), "night": d.price.check_in,
                "price": cad(d.price.total), "usual": cad(d.usual), "pct": round(d.pct * 100),
                "checks": d.checks, "lowest": cad(d.lowest), "url": d.price.url,
                "better": {"night": b.check_in, "price": cad(b.total)} if b else None}

    threshold, good = cfg.get("drop_threshold", 0.4), cfg.get("good_price", 0.2)
    stays = []
    for p in {p.stay: p for p in run.prices if p.check_in > run.day}.values():
        d = by_stay.get(p.stay)
        stays.append({"id": p.hotel_id, "hotel": p.hotel, "place": core.short(p.place), "stars": p.stars,
                      "guests": p.guests, "night": p.check_in, "price": cad(p.total), "url": p.url,
                      "usual": cad(d.usual) if d else None, "pct": round(d.pct * 100) if d else None,
                      "history": history[p.stay]})
    return {
        "day": run.day, "rate": rate, "rate_day": rate_day, "threshold": round(threshold * 100),
        "places": [core.short(d["name"]) for d in cfg["destinations"]],
        "nights": sorted({s["night"] for s in stays}),
        "new": [drop(a) for a in alerts if a.price.day == run.day],
        "deals": [drop(d) for d in drops if d.pct >= threshold],
        "still_on": [{**drop(a), "was": cad(a.price.total), "price": cad(p.total),
                      "pct": round((1 - p.total / a.usual) * 100), "since": a.price.day}
                     for a, p in core.still_on(runs, alerts, cfg) if by_stay.get(p.stay) is None
                     or by_stay[p.stay].pct < threshold],
        "good": [drop(d) for d in drops if good <= d.pct < threshold],
        "warnings": run.warnings, "stays": stays,
        "hotels": len({p.hotel_id for p in run.prices}),
        "calibrating": sum(s["usual"] is None for s in stays),
    }


def money(n: int) -> str:
    return f"C${n:,}"


def _line(d: dict) -> str:
    text = (f"- **{d['hotel']}**, {d['place']}, {core.nice_day(d['night'])}: {money(d['price'])}, "
            f"{d['pct']}% under its usual {money(d['usual'])}. [Expedia]({d['url']})")
    if d["better"]:
        text += f"\n  {core.nice_day(d['better']['night'])} is cheaper still, at {money(d['better']['price'])}."
    return text


def markdown(r: dict) -> str:
    """No tables: they scroll sideways on a phone."""
    n, t = len(r["deals"]), r["threshold"]
    head = (f"No luxury hotel is {t}% off today." if not n else
            f"{n} luxury hotel night{'s are' if n > 1 else ' is'} {t}% off or more.")
    out = [f"# {head}", "", f"{core.nice_day(r['day'])}. One night for two, taxes and fees included, in Canadian dollars.", ""]
    for title, rows in ((f"{t}% off or more", r["deals"]), ("Good prices, short of an alert", r["good"])):
        if rows:
            out += [f"**{title}**", "", *map(_line, rows), ""]
    if r["still_on"]:
        out += ["**Earlier alerts, still cheap**", ""]
        out += [f"- **{d['hotel']}**, {d['place']}, {core.nice_day(d['night'])}: {money(d['price'])} now, "
                f"{money(d['was'])} on {core.nice_day(d['since'])}. [Expedia]({d['url']})" for d in r["still_on"]]
        out.append("")
    if r["warnings"]:
        out += ["**Check these**", "", *(f"- {w}" for w in r["warnings"]), ""]
    out.append(f"{r['hotels']} hotels, {len(r['stays'])} nights priced, {r['calibrating']} still too new to judge. "
               f"US$1 = C${r['rate']:.4f}, Bank of Canada, {core.nice_day(r['rate_day'])}.")
    return "\n".join(out) + "\n"


def html(r: dict) -> str:
    data = json.dumps(r, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", data)
