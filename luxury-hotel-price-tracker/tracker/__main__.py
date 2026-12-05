"""CLI.  Run from the luxury-hotel-price-tracker/ folder:

    python -m tracker plan                      # searches to run this round (JSON)
    python -m tracker ingest data/snapshots/*.json
    python -m tracker check                     # writes alerts/latest.md, exit 2 if new drops
    python -m tracker status
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from . import core

ROOT = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="tracker")
    p.add_argument("--config", default=ROOT / "config.json")
    p.add_argument("--db", default=ROOT / "data" / "prices.db")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan")
    ing = sub.add_parser("ingest")
    ing.add_argument("files", nargs="+")
    chk = sub.add_parser("check")
    chk.add_argument("--out", default=ROOT / "alerts" / "latest.md")
    chk.add_argument("--all", action="store_true", help="show every current drop, not only new ones")
    sub.add_parser("status")
    args = p.parse_args(argv)

    cfg = core.load_config(args.config)

    if args.cmd == "plan":
        print(json.dumps(core.plan(cfg), indent=2))
        return 0

    conn = core.connect(args.db)

    if args.cmd == "ingest":
        total = 0
        for f in args.files:
            with open(f, encoding="utf-8") as fh:
                total += core.ingest_snapshot(conn, json.load(fh), cfg.get("min_star_rating", 4.5))
        print(f"ingested {total} new observations")
        return 0

    if args.cmd == "check":
        drops = core.detect_drops(conn, cfg)
        shown = drops if args.all else core.new_alerts(conn, drops, cfg)
        md = core.render_markdown(shown, cfg["drop_threshold"])
        Path(args.out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.out).write_text(md, encoding="utf-8")
        print(md)
        print(json.dumps([asdict(a) for a in shown]), file=sys.stderr)
        return 2 if shown else 0

    if args.cmd == "status":
        print(json.dumps(core.summary(conn), indent=2))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
