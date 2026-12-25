# Daily run

The instructions the scheduled task follows. Prices reach the tracker straight from Expedia's replies; nobody retypes them.

1. In `/home/user/Data-Analytics-Projects`, check out and pull `claude/luxury-hotel-tracker-v2` (re-clone chalia1/data-analytics-projects if the folder is gone; if the branch isn't on GitHub, stop and say so). `cd luxury-hotel-price-tracker`.
2. Note the UTC time. Run `python3 -m tracker plan`. Give all 42 searches to ONE subagent: one Expedia `search_hotels` call per entry, sending every field exactly as printed (`search_destination`, when present, replaces `destination`), plus `user_locale` en-CA, `user_location` Toronto ON CA and `client_device_info` ClaudeCode / desktop. Add nothing else, no `query_text` above all: a missing or extra field changes which hotels come back. It copies no prices and reports only failed searches.
3. Get this session's own id with `get_session`, then page back through `list_events` (kinds user and assistant, limit 100, `before_id` = the last page's `first_id`) until the time from step 2. Each page is saved to a file by itself.
4. `python3 -m tracker harvest <those files> --since <time from step 2>`. If it lists missing searches, repeat those once and harvest again. Never fill a gap by hand.
5. If the Bank of Canada rate in `config.json` is over 4 days old, read the newest from https://www.bankofcanada.ca/rates/exchange/daily-exchange-rates/ and save it: `python3 -m tracker rate <rate> <date>`.
6. `python3 -m tracker check`. Exit code 2 means a new 40% drop, not an error. Repeat that one Expedia search before alerting. If the price has moved, harvest again and re-run `check`.
7. Commit `data/`, `alerts/`, `page/` and `config.json` as "Hotel price check YYYY-MM-DD" and push to `claude/luxury-hotel-tracker-v2`. If the push is refused, say so and don't work around it.
8. Update the page "Luxury hotel prices" (artifact a73d3283-b253-420e-a5c9-8fecd1213634) with `page/index.html`.
9. Only for a new, confirmed 40% drop, send a push notification under 200 characters: "HOTEL DEAL:", hotel, city, night, price in C$ against its usual price.
10. Reply with the text of `alerts/latest.md`, in C$ only. Put anything under "Check these" first.
