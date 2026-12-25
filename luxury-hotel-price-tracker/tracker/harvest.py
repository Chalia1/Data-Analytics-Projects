"""Build a snapshot straight from Expedia's own replies, so no price is ever retyped.

The Expedia searches run inside a Claude session. That session's log (the
claude-code-remote `list_events` tool, saved to files) holds every reply in full.
This reads those files, pairs each reply with the search that asked for it, and
keeps the ones that match today's plan.
"""
from __future__ import annotations

import json
from pathlib import Path

FIELDS = ("hotel_id", "hotel_name", "star_rating", "guest_rating", "guest_review_count",
          "avg_nightly_rate_with_fees", "total_price", "total_strikeout_price",
          "checkin_date", "checkout_date", "currency")
FILTERS = ("star_ratings", "property_themes", "property_types", "sort_type")  # limit may vary


def _events(path: Path) -> list[dict]:
    text = path.read_text(encoding="utf-8")
    start = text.find('{"ccr"')
    if start < 0:
        raise ValueError(f"{path.name}: not a saved list_events result")
    return json.JSONDecoder().raw_decode(text[start:])[0]["ccr"]["data"]


def _blocks(event: dict):
    for kind in ("user", "assistant"):
        raw = (event.get(kind) or {}).get("internal_anthropic_catchall") or {}
        content = (raw.get("message") or {}).get("content")
        if isinstance(content, list):
            yield from (b for b in content if isinstance(b, dict))


def _text(block: dict) -> str:
    c = block.get("content")
    if isinstance(c, str):
        return c
    return "".join(p.get("text", "") for p in c or [] if isinstance(p, dict))


def harvest(paths: list[Path], plan: list[dict], since: str | None = None) -> tuple[dict, list[dict]]:
    """Return (snapshot, plan entries with no usable reply). Later replies win."""
    asked: dict[str, dict] = {}
    replies: list[tuple[str, str, dict]] = []
    for p in paths:
        for ev in _events(Path(p)):
            at = ev.get("created_at", "")
            if since and at < since:
                continue
            for b in _blocks(ev):
                if b.get("type") == "tool_use" and b.get("name", "").endswith("search_hotels"):
                    asked[b["id"]] = b["input"]
                elif b.get("type") == "tool_result" and not b.get("is_error"):
                    t = _text(b)
                    if '"occupants"' in t[:200]:
                        try:
                            replies.append((at, b["tool_use_id"], json.loads(t)))
                        except json.JSONDecodeError:
                            pass  # cut-off reply: treated as missing
    found: dict[tuple, tuple[str, dict]] = {}
    for at, use_id, reply in sorted(replies, key=lambda r: r[0]):
        q = asked.get(use_id)
        if q and reply.get("data"):
            found[_key(q, q.get("destination"))] = (at, reply)

    results, missing, stamps = [], [], []
    for e in plan:
        hit = found.get(_key(e, e.get("search_destination", e["destination"])))
        if not hit:
            missing.append(e)
            continue
        at, reply = hit
        stamps.append(at)
        results.append({
            "destination": e["destination"],
            "response": {
                "occupants": [{"adults": sum(o.get("adults", 0) for o in reply.get("occupants", []))}],
                "data": [{k: h[k] for k in FIELDS if h.get(k) is not None} for h in reply["data"]],
            },
        })
    observed = max(stamps)[:19] + "+00:00" if stamps else None
    return {"observed_at": observed, "results": results}, missing


def _key(q: dict, place: str) -> tuple:
    """A reply only counts if it was asked with the plan's filters and is the first page."""
    return (place, q.get("check_in_date"), q.get("check_out_date"), q.get("adult_count"),
            json.dumps([q.get(f) for f in FILTERS]), q.get("offset") or 0)
