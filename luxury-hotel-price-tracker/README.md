# Luxury hotel price tracker: Ontario and Quebec

Alerts when one night at a hotel rated 4.5 stars or more drops 40% or more. Covers Toronto, Ottawa, Niagara-on-the-Lake, Muskoka, Montreal, Quebec City and Mont-Tremblant, for the next six Fridays, one night, two adults.

- **What counts as a drop:** the price today against the median of the *same hotel's same night* over the last 30 days, with at least 3 earlier days of prices. Other nights and Expedia's crossed-out "was" price are never used.
- **What is compared:** the full price for the stay, taxes and fees included. The nightly rate Expedia shows leaves out fees that can add 80%.
- **Currency:** Expedia answers in US dollars. Comparisons use those; everything you read is in Canadian dollars at the Bank of Canada rate.

## Output

- `alerts/latest.md`: the short daily message.
- `page/index.html`: the price board, made for a phone. Cheapest night per city, every hotel per night, price history.

Both list 40% drops, good prices (20% or more, never a notification), earlier alerts that are still cheap, a cheaper night at the same hotel, and a "Check these" list when something looks wrong.

## Commands

```bash
python3 -m tracker plan                      # today's 42 searches
python3 -m tracker harvest LOG... --since T  # snapshot from the session's own log
python3 -m tracker check                     # exit code 2 = new alerts
python3 -m tracker rate 1.4339 2026-12-24    # save the exchange rate by hand
python3 -m unittest discover -s tests
```

`data/snapshots/` is the only stored state. Alerts are replayed from it on every run, so running twice, or fixing a snapshot and running again, is safe. The old `prices.db` held the same 3,059 prices and is no longer needed.

The daily steps are in [ROUTINE.md](ROUTINE.md), and what changed on Dec 25, 2026 is in [CHANGES.md](CHANGES.md). Settings are in `config.json`.

## Limits

- Expedia only, through Claude's connector. Hotels that don't sell there are missing.
- Expedia returns 20 hotels at most per search. In Toronto and Montreal the second page held only condo rentals (checked Dec 25, 2026).
- With no match at all, Expedia drops the star filter and returns any hotel. The tracker discards those and says so.
- A hotel that isn't returned may be sold out or just left out. The tracker can't tell which.
