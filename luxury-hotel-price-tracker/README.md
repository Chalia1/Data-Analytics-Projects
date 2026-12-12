# Luxury hotel price tracker — Ontario & Quebec

This tracker flags any 4.5★+ hotel in Toronto, Ottawa, Niagara-on-the-Lake, Muskoka, Montreal,
Quebec City or Mont-Tremblant when the **nightly price per room drops 40% or more**.

## What "40% drop" means here (read this first)

Each drop is measured against the **same hotel, same stay dates, same party size**, using the **median price seen for that stay over the last 30 days** (at least 3 earlier checks needed).

Two comparisons are left out on purpose, because they produce fake deals:

- **The site's strike-through "was" price.** In the first real pull, The Hazelton showed $872 → $598 (−31%). That "was" figure is a marketing number, not a price anyone actually saw. It is stored but never used.
- **Different dates.** A January Tuesday is always cheaper than a July Saturday. Comparing the two is seasonality, not a deal.

The median ignores a single price spike. So one inflated quote can't make a normal price look like a 40% drop (there's a test for this).

Expect alerts to be **rare**. Five-star properties seldom cut a specific stay by 40%. When they do, it's usually close to the date, as unsold rooms get dumped 1–10 days out.

## How it works

```
plan  ──► 42 searches (7 destinations × next 6 Fridays, 1 night, 2 adults)
            │  run through Expedia (MCP search_hotels)
            ▼
ingest ──► data/prices.db  (SQLite, one row per hotel × stay × check time)
            ▼
check  ──► alerts/latest.md  + exit code 2 if there are new drops
```

Stays are tied to fixed weekdays, so each Friday gets re-checked on every run until it passes. That is how each stay builds up its own price history.

```bash
python -m tracker plan                        # JSON list of searches for this run
python -m tracker ingest data/snapshots/*.json
python -m tracker check                       # only drops not already alerted
python -m tracker check --all                 # every current drop
python -m tracker status
python -m unittest discover -s tests          # 9 tests
```

Snapshot format (one file per run, in `data/snapshots/`):

```json
{"observed_at": "2026-12-05T22:05:00+00:00",
 "results": [{"destination": "Toronto, Ontario, Canada", "response": { ...raw Expedia search_hotels JSON... }}]}
```

Each hotel entry in `response.data` needs only `hotel_id`, `hotel_name`, `star_rating`,
`guest_rating`, `avg_nightly_rate_with_fees`, `total_price`, `total_strikeout_price`,
`checkin_date`, `checkout_date`, `currency`. `url` is optional; a booking link is built from `hotel_id`.

## Schedule
A scheduled Claude task, "Ontario/Quebec luxury hotel price check", runs every day at
7:52 a.m. Toronto time, the same minute as the YYZ fare check. It runs in its own Claude
conversation (separate from the flight one, so a failure in one doesn't stop the other). It runs the plan, then does the Expedia searches,
then ingests and checks. It commits `data/` and `alerts/` to this branch and sends a push
notification only when there are new 40%+ drops.

Each search in the plan may also carry `property_types`, `sort_type` and `search_destination`. Pass all of them to Expedia, and use `search_destination` as Expedia's `destination` when it's present. Each snapshot still records the plan's `destination` label, so the price history stays under the same name. These come from per-destination `query` and `search` overrides in `config.json`:
- **Muskoka** is searched as Minett, Ontario, at 4–5★. A plain "Muskoka" search returns Bracebridge motels; Minett finds JW Marriott The Rosseau.
- **Mont-Tremblant** is searched for hotels and resorts at 4–5★, sorted most expensive first. That finds Fairmont Tremblant and Hôtel Quintessence.

Settings live in `config.json`: threshold, star floor, destinations, weekdays, how far ahead to look, and how much further a stay must fall before it alerts again (`realert_step`, 5 points).

## Limitations

- **Data source = Expedia only, via Claude's Expedia connector.** There is no free public hotel-price API. Scraping Booking or Expedia directly breaks their terms and gets blocked. To run this without Claude, write an adapter that outputs the snapshot format above (e.g. from Amadeus Hotel Search or a paid rate API).
- Prices come back in **USD** even for Canadian searches. Each price is only ever compared with prices in the same currency.
- Expedia's 5★ filter also returns 4.5★ properties. `min_star_rating: 4.5` keeps them. Raise it to 5 for strict five-star only.
- Each search returns the top ~10 results. Small luxury inns that rank lower won't be tracked unless you add them as their own destination.
