# YYZ Flight Deal Alerts

Daily check of round-trip economy fares from Toronto Pearson (YYZ) on a **rolling window
3–6 months ahead**. Each day, `plan_searches.py` picks departures between today+90 and
today+180 days, one every 21 days, moved to the next Saturday, for 7-night trips (5 dates).
It covers Cancun, Mexico City, Punta Cana, Montego Bay, London (all airports), Dublin,
Lisbon, Paris, Rome, Toulouse and Amsterdam: 55 searches a day. Every search is
**nonstop only** except Rome and Toulouse (see caveats), so no itinerary connects through the US.

A fare counts as a deal when it is **30% or more below that route's baseline**: the
median of every price we have logged for the same destination and **departure month**.
Grouping by month lets history keep building as the dates roll forward. The report also
flags **new lows**, meaning the cheapest price seen so far for that destination and month.

## How it runs
A scheduled Claude Code session fires every morning and does the following:
1. `python plan_searches.py` prints today's searches (destination, dates, stops, limit).
   It runs one Expedia search per entry, sorted by price.
2. It writes the results to a JSON file and runs `python check_deals.py <file>`. The
   US-connection filter stays on as a safety net.
3. It commits `data/price_history.csv` and `data/alerts.md`.
4. It sends a push notification with deals, new lows, and today's cheapest fares.

To change the window, trip length or spacing, edit `schedule` in `watchlist.json`.

A destination and month stay in **calibration** until they have 7 logged prices. They
don't alert before then.

## Caveats
- Nonstop-only searches miss one-stop itineraries through Canada or Europe, such as
  Air Transat via Montreal.
- The cheapest fare is often basic or ultra-low-cost (Flair, Basic, Light), which
  usually means paid bags and no changes. Read the fare rules before booking.
- Rome and Toulouse have no nonstop from YYZ, so they are searched with up to 1 stop (10
  results, Rome on Air Canada only) and connections through the US are filtered out.
  Their prices aren't comparable with the nonstop routes.
- Prices are shown in **CAD**, per adult, round trip. Expedia only returns USD, so
  `price_history.csv` stays in USD (keeps baselines consistent) and `check_deals.py`
  converts every price in the report. It uses the Bank of Canada daily rate when
  bankofcanada.ca is reachable, otherwise `usd_to_cad` in `watchlist.json` (update it if
  the rate drifts). Reports in `alerts.md` before 2026-12-12 are in USD.
- Rows with windows like `d23-r01` in `price_history.csv` are from the Dec 23/24 →
  Jan 1–3 Christmas tracker (Oct 19 – Dec 5, 2026). `xmas` rows are from the earlier
  Dec 21–Jan 4 window, and `data/archive_6wk_2026-10-19.csv` holds the 6-week test run.
  None of them match a `YYYY-MM` window, so they don't affect the rolling baselines.
