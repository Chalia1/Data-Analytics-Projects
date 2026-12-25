"""Run from the luxury-hotel-price-tracker/ folder:

    python3 -m tracker plan                       today's searches (JSON)
    python3 -m tracker harvest LOG... [--since T] build today's snapshot from saved session logs
    python3 -m tracker check                      write alerts/latest.md and page/index.html;
                                                  exit code 2 when there are new alerts
    python3 -m tracker rate 1.4339 2026-12-24     save the Bank of Canada rate by hand
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from . import core, report
from .harvest import harvest

ROOT = Path(__file__).resolve().parent.parent
CONFIG, SNAPSHOTS = ROOT / "config.json", ROOT / "data" / "snapshots"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tracker", description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    h = sub.add_parser("harvest")
    h.add_argument("logs", nargs="+", type=Path)
    h.add_argument("--since", help="ignore replies before this UTC time, e.g. 2026-12-26T12:50")
    sub.add_parser("check")
    r = sub.add_parser("rate")
    r.add_argument("rate", type=float)
    r.add_argument("day", type=date.fromisoformat)
    args = p.parse_args(argv)
    cfg = core.load_config(CONFIG)

    if args.cmd == "plan":
        print(json.dumps(core.plan(cfg), indent=1))
        return 0

    if args.cmd == "rate":
        if not 1 < args.rate < 2:
            p.error("that doesn't look like Canadian dollars per US dollar")
        cfg["usd_to_cad"] = {"rate": args.rate, "date": args.day.isoformat(), "source": "Bank of Canada"}
        CONFIG.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return 0

    if args.cmd == "harvest":
        snap, missing = harvest(args.logs, core.plan(cfg), args.since)
        for m in missing:
            print(f"missing: {m['destination']} {m['check_in_date']}", file=sys.stderr)
        if not snap["results"]:
            print("no Expedia replies found in those logs", file=sys.stderr)
            return 1
        snap["missing"] = [{k: m[k] for k in ("destination", "check_in_date")} for m in missing]
        out = SNAPSHOTS / (snap["observed_at"][:16].replace(":", "") + "Z.json")
        out.write_text(json.dumps(snap, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"{out.relative_to(ROOT)}: {len(snap['results'])} searches, {len(missing)} missing")
        return 0

    result = report.build(core.load_runs(SNAPSHOTS, cfg), cfg, core.usd_to_cad(cfg))
    text = report.markdown(result)
    for path, body in ((ROOT / "alerts" / "latest.md", text), (ROOT / "page" / "index.html", report.html(result))):
        path.parent.mkdir(exist_ok=True)
        path.write_text(body, encoding="utf-8")
    print(text)
    return 2 if result["new"] else 0


if __name__ == "__main__":
    sys.exit(main())
