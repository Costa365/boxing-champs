# World Boxing Champions

Minimal FastAPI project that scrapes Wikipedia's "List of current world boxing champions" and exposes a small web UI showing current champions by weight division. WBA, WBC, IBF, WBA and Ring titles are shown - including regular and interim champions.

Available at [https://boxing.costa365.site](https://boxing.costa365.site).


## Quick start (docker compose)


```bash
docker compose up --build
```

Then open `http://127.0.0.1:8022/` in your browser.


### Notes
- The app scrapes live data from Wikipedia and therefore requires outbound internet access from the host or container.
- Wikipedia champion scans and nationality retries both run every three hours. Each successful scan also immediately triggers nationality lookups for missing flags.
- The `templates/` and `static/` directories are included in the Docker image so the UI is served by the FastAPI app.
- Wikipedia page structure can change; if the parser fails, the HTML structure likely changed and parser needs tweaks.

## Configuration

- NEW_FLAG_DAYS: (optional) Number of days to mark a champion as "new" next to their `Since:` date. Defaults to `14`. You can set it in both development and production docker-compose files (`docker-compose.yml` and `docker-compose-prod.yml`) under the `environment:` section for the `wboxing_api` service.
- NATIONALITIES_FILE: (optional) Path to the JSON file used to cache each champion's nationality flag. Defaults to `app/nationalities.json`. The cache is populated lazily by a background task keyed by Wikipedia URL. Lookup order per boxer:
  1. **Manual `ringUrl` override** — if the entry has a `ringUrl` field set by hand, fetch that [ringmagazine.com](https://www.ringmagazine.com) fighter page and read the embedded `countryCode`.
  2. **Wikidata** — resolve the Wikipedia page to a Wikidata entity, read `P27` (country of citizenship) and that country's `P297` (ISO 3166-1 alpha-2 code).
  3. **Wikipedia categories** — read the Wikipedia article's categories, match `Category:<Demonym> (male|female)? boxers` (e.g. *English male boxers*, *Cuban male boxers*), and map the demonym to an ISO code via a curated table in `main.py`. Handles boxers whose Wikidata entry has no P27 set.

Flag images are served by [flagcdn.com](https://flagcdn.com). Every successful Wikipedia scan immediately triggers a background enrichment pass, so new champions receive flags as soon as their nationality lookups finish. Resolved flags update all of the boxer's current titles, even if another scan finishes during the lookup. Cache misses are stored as `flagUrl: null` and re-tried on every enrichment pass, with a periodic retry every three hours. To pin a specific Ring page for a boxer, add `ringUrl` to their entry:
  ```json
  "https://en.wikipedia.org/wiki/Hamzah_Sheeraz": {
    "name": "Hamzah Sheeraz",
    "flagUrl": null,
    "ringUrl": "https://www.ringmagazine.com/fighters/hamzah-sheeraz-abc123"
  }
  ```
- NATIONALITY_REQUEST_DELAY: (optional) Seconds to wait between nationality lookups. Defaults to `1.5`.

## World title fight ticker

The ticker shows all selected fights within 30 days either side of today (UTC).
It extends each list independently to at least five when more entries are available.
Unconfirmed bouts stay under **Awaiting result** for the next two UTC dates.

Maintain the schedule in [app/fights.json](app/fights.json). Add one entry per bout with
the advertised date (YYYY-MM-DD), a matchup in the form `First Boxer vs. Second Boxer`,
a title including all belts, and an HTTPS source. Remove cancellations and edit postponed dates.
For manual results, add a `result` such as `KO 5` or `Draw`, update the matchup and link to a report.
Manual results take priority.

### Optional automatic results

Get a [free BoxingAPI key](https://boxingapi.net/account) and set
`BOXING_API_KEY=your_key_here` in the project root's ignored `.env` file.
Recreate the service with `docker compose up -d --build` (add `-f docker-compose-prod.yml`
after `compose` for production). Without Compose, export the variable before starting Uvicorn.

With a key the server checks on startup and every three hours for unresolved scheduled bouts.
It checks [today](https://boxingapi.net/documentation/results-today) and
[yesterday](https://boxingapi.net/documentation/results-yesterday) in UTC when relevant.
Only completed, undisputed matches with both names and a date within one day of the listing
are saved to `app/fight-results.json`. The app keeps using cached results during outages.
A provider delay, a name mismatch or a result beyond the first 150 professional bouts per day
can require a manual update. No fights are added to the schedule automatically.

A single continuously running worker makes at most 48 requests per day (eight checks,
two endpoints, up to three pages each). Restarts, additional workers and other uses of the
same key can exhaust the [free quota](https://boxingapi.net/pricing).
