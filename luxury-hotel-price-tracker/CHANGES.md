# Changes, Dec 25, 2026

The state before these changes is commit 9fb3aa7 on `claude/wonderful-bell-0u1psj`.

## Checked

- All 5,537 hotel prices in the 21 daily snapshots (Dec 5 to 25) match Expedia's own replies. None needed correcting.
- Both past alerts were real prices.

## Fixed

| What | Before | Now |
|---|---|---|
| Hotels priced on Dec 25 | 25 | 49 |
| Nights priced on Dec 25 | 117 | 281 |
| Château Frontenac alert, Dec 11, for Jan 8 | US$326 before tax, 47% under US$617 | C$601 with tax, 45% under C$1,098 |
| Auberge Saint-Antoine alert, Dec 16, for Jan 8 | US$243 before tax, 50% under US$484 | C$414 with tax, 50% under C$825 |

- **Missing hotels.** From Dec 22 the job stopped sending a free-text note with each search. Without it, "5 stars" meant exactly 5.0, and 15 hotels rated 4.5 disappeared with no warning. The search now asks for 4 and 5 stars and drops the 4.0s.
- **Old prices.** A hotel Expedia left out kept its last price as if it were today's. Only today's prices count now.
- **Fees.** Drops are measured on the full price, not the nightly rate.
- **Rentals.** Condo rentals with a star rating but few reviews are left out.

## Added

- Canadian dollars throughout, a message with no tables, and the phone page.
- Good prices from 20% under usual, on the page and in the message only.
- Earlier alerts stay listed while they're still 25% under the usual price they alerted on.
- A cheaper night at the same hotel. The Dec 11 Frontenac alert would have said Jan 15 cost C$566.
- A warning when a city suddenly returns far fewer hotels, or a search fails.
- Prices copied from Expedia's replies by script.

## Not built

- **Weeknights or two-night stays:** each adds 42 searches a day.
- **A lower alert level:** in 21 days, 40% would have alerted on 2 nights, 30% on 4, 25% on 7 and 20% on 19.
- **Taking cancellation terms into account:** Expedia's connector doesn't return them.
- **A second price source:** there is no free one.
