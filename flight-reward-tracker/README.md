# Flight reward tracker

Watches business class award seats for one trip and records every change in SQLite.
Python 3.11+, no dependencies.

Copy `config.example.json` to `config.json` and enter your trip. `config.json` is
gitignored so travel plans stay out of the repository. The example trip is made up.

Watch each leg in parts too, because the feed mostly tracks nonstop routes.
Seats on both parts do not guarantee the through itinerary is bookable at one price.

## Run

Needs a paid seats.aero Pro account; create the key at https://seats.aero/settings.

    export SEATS_AERO_API_KEY=...
    python3 tracker.py
    python3 -m unittest

Exit code 1 means at least one check failed. Edit `config.json` to change the trip.

## Limits

- **BA is not in the API.** Qatar Privilege Club stands in for it. BA may show
  different seats and charge different Avios and fees, so confirm on ba.com.
- Aeroplan cannot book Qatar Airways, so do not list it for Qatar legs.
- Data is cached. Entries over 24 hours old are marked STALE.
- The feed hides expensive dynamic awards and mixed-cabin trips by default.
- Taxes are read as hundredths of the currency unit. Check the first live result.
- It reports changes when run. It does not schedule itself or send notifications.
