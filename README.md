# Travel Advice Change Monitor (Formerly Book Automation Scraper)

n8n workflows recording: https://drive.google.com/file/d/1xoO3XjETed3dJSw9YHd6VCaC7zuEGD45/view?usp=sharing

A scheduled pipeline that scrapes GOV.UK foreign travel advice for 226 countries and territories, loads only the differences into PostgreSQL, and sends a Telegram alert when a run fails.

**Stack:** Python, Playwright, FastAPI, PostgreSQL, n8n, Docker Compose, pytest

## How it works

```mermaid
flowchart LR
    A[n8n daily schedule] -->|POST /run| B[FastAPI service]
    B --> C[Playwright scraper]
    C -->|one page per country| D[GOV.UK travel advice]
    C --> E[Incremental loader]
    E --> F[(PostgreSQL)]
    A -->|on failure| G[Telegram alert]
    H[n8n freshness check] -->|GET /health| B
    H -->|on failure| G
```

1. n8n calls `POST /run` once a day.
2. The scraper checks `robots.txt`, reads the country list, then visits each page with a pause in between.
3. The loader compares the scrape with the stored data and writes only what changed, in one transaction.
4. Every run is recorded in `pipeline_runs`, including failed ones.
5. A failed run returns HTTP 500, which triggers the n8n error workflow.

## Change detection

Each row stores a SHA-256 hash of its tracked columns: country, updated date, latest update and warnings.

| Situation | Action |
|---|---|
| Country not in the table | Insert, log as `new` |
| Hash differs | Update, log old and new values |
| Hash matches | Only update `last_seen_at` |
| Country missing from the scrape | Set `is_active = false`, log as `removed` |

## Tables

| Table | Contents |
|---|---|
| `travel_advice` | Current state, one row per country |
| `travel_advice_changes` | History of new, changed and removed rows, with old and new values as JSON |
| `pipeline_runs` | Status, counts and any error for each run |

The `books` and `book_changes` tables come from the first version, which was built against the [Books to Scrape](https://books.toscrape.com) sandbox.

## Quick start

You need Docker with Docker Compose.

1. Copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`. Use letters and numbers only, because it goes into a connection URL.

2. Build and start the services. The tables are created the first time the database starts.

   ```bash
   docker compose up -d --build
   ```

3. Try five countries without saving anything:

   ```bash
   docker compose run --rm -e LIMIT=5 scraper python -m app.scrape
   ```

4. Run the full pipeline. It takes several minutes. In Windows PowerShell, use `curl.exe` instead of `curl`.

   ```bash
   curl -X POST http://localhost:8000/run
   ```

The response shows the counts for the run:

```json
{"run_id": 2, "status": "success", "scraped": 226, "inserted": 0, "changed": 3, "unchanged": 223, "removed": 0}
```

## API

| Endpoint | Result |
|---|---|
| `POST /run` | Runs the pipeline. Returns 409 if a run is in progress, or 500 if it fails. |
| `GET /health` | Returns 200 if a run succeeded in the last 26 hours, otherwise 503. |

## Settings

These optional settings go in `.env`:

| Variable | Default | Purpose |
|---|---|---|
| `START_URL` | `https://www.gov.uk/foreign-travel-advice` | Page that lists the countries |
| `USER_AGENT` | `travel-advice-portfolio-project/1.0` | How the scraper identifies itself |
| `LIMIT` | `0` | Number of countries to scrape. `0` means all. |

## Scheduling and alerts

The n8n setup has three workflows:

| Workflow | Nodes |
|---|---|
| Pipeline Alert | Error Trigger → Telegram |
| Daily run | Schedule Trigger → HTTP Request (`POST /run`, 30-minute timeout) |
| Freshness Check | Schedule Trigger → HTTP Request (`GET /health`) |

The last two use Pipeline Alert as their error workflow. When n8n runs in Docker Desktop, it reaches the API at `http://host.docker.internal:8000`.

## Tests

```bash
docker compose run --rm --build scraper python -m pytest
```

The seven tests cover parsing, a repeated load, new, changed and removed rows, a new warning, a country that returns, and a rejected partial scrape. They use a temporary schema, so they don't touch real data.

## Design decisions

- **Partial scrapes are rejected.** If a scrape returns under 80% of the known countries, nothing is loaded. Otherwise, a half-finished run would mark many countries as removed.
- **The "Still current at" date is not tracked.** It changes every day, so every row would look changed on every run.
- **Parsing fails loudly.** A missing or unreadable "Updated" date stops the run, so a page layout change isn't missed.
- **Runs can't overlap.** A PostgreSQL advisory lock blocks a second run while one is in progress.
- **n8n calls an API instead of running a command.** n8n 2.0 disables its Execute Command node by default for security reasons.

## Results

| Measure | Value |
|---|---|
| Period | [START DATE] to [END DATE] |
| Successful runs | [N] of [N] |
| Pages per run | [N] |
| Real changes detected | [N] |

## Limitations

- GOV.UK also publishes this data as JSON through its Content API, which would be the better choice in production. This project uses Playwright to practise browser scraping.
- n8n runs on the same machine as the pipeline, so it can't send an alert while that machine is off.
- One page that still fails after three attempts fails the whole run.

## Data source and licence

Data comes from [GOV.UK foreign travel advice](https://www.gov.uk/foreign-travel-advice). GOV.UK [permits scraping](https://www.gov.uk/help/reuse-govuk-content) that respects its `robots.txt`, which the scraper checks on every run.

Contains public sector information licensed under the [Open Government Licence v3.0](https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/).

This is a portfolio project and is not affiliated with GOV.UK. Don't use its data to make travel decisions.
