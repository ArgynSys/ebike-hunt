# Architecture

## Runtime flow

```mermaid
flowchart LR
  Q[SQLite queries] --> U[UCB1 yield scheduler]
  U --> P[Patchright browser]
  P --> X[Xvfb display :99]
  X --> M[Marketplaces]
  M --> C{Challenge detected?}
  C -->|yes| N[Human operator via authenticated noVNC]
  C -->|no| F[Listing normalization and scoring]
  N --> F
  F --> D[(SQLite WAL + FTS5)]
  F --> QM[Query miner]
  QM --> Q
  D --> W[Bounded worker pool]
  W --> D
  D --> A[FastAPI + PWA screener]
```

The scheduler selects up to three eligible queries per marketplace each scan. With the default 10-minute interval, this is up to 12 query attempts per cycle across four sources; the interval cannot be configured below 10 minutes. A single scan lock prevents scheduled and manual runs from overlapping. Per-request waits remain bounded and adaptive, and a detected challenge pauses that source for manual review while other sources continue. Avito seeds cover a country-wide newest-first search (`s=104`), a target-city path, a private-seller pass, and donor terms. The other marketplaces share the same query pool but apply their own search URL. The browser uses a persistent profile so an operator can complete a challenge; the app does not solve or evade a challenge automatically.

## Query miner and yield scheduler

`query_miner.py` owns the portable seed set, UCB1 selection, result history, mining rules, and archival. `queries` stores marketplace, query text, region, sort mode, category, pull count, valid and high-value counts, private-seller counts, best unit cost, cooldown, origin, consecutive empty pulls, and archive time. `query_runs` preserves per-pull metrics for telemetry.

After a pull, valid private listings and listings at or below 1,300 ₽/100 Wh are mined for stable battery terms, formats, model names, cell brands, and useful bigrams. They are combined with a category anchor and inserted as `origin='mined'`. The active mined pool is bounded. An eligible query with five consecutive pulls and zero valid results is archived; later successful data can unarchive it.

The scheduler uses this reward:

```text
mean = (valid + 2.5 × top_value + 1.5 × private + price_yield) / pulls
UCB1 = mean + 1.4 × sqrt(2 × ln(total_pulls) / pulls)
price_yield = max(0, 1 - best_руб_на_100Wh / 1800)
```

Untested hypotheses have infinite exploration priority. Queries with repeatable private, high-value results and lower unit costs gain higher mean yield.

## Browser and worker layers

`parsers/browser.py` hosts Patchright sessions under Xvfb. Search requests are paced per marketplace with a bounded PID-style controller that uses recent response latency. Timeouts increase spacing; challenge pages pause for human review and cool down the source. It does not rotate IPs or automate challenge solving.

Strong candidates and private listings with incomplete capacity are placed in `detail_queue`. The next browser pass opens queued listing cards and captures the body text, then `filter.py` extracts BMS current, chemistry, dimensions, city, and delivery hints.

`workers.py` uses a bounded `ThreadPoolExecutor` for independent maintenance work:

- re-evaluate stored items after configuration or scoring changes;
- rebuild and optimize the FTS5 index;
- download a limited batch of preview images and store a difference hash plus image dimensions.

Browser work stays serialized per source; maintenance uses separate SQLite connections and WAL. Image hashes are persisted for comparing re-posts and feed future duplicate matching. Network image downloads have size and timeout limits.

## Scoring and unit economics

The target baseline is configured with `TARGET_VOLTAGE`, `TARGET_SERIES`, `BASE_WH`, `BASE_RESALE_RUB`, and `TARGET_CITY`. Typical pack energy is nominal voltage times the lower stated Ah value. `gain_pct` is `(Wh - BASE_WH) / BASE_WH × 100`; `net_upgrade_cost` is effective price minus the configured resale estimate.

Effective cost adds:

- configured replacement charger cost when the listing lacks a suitable charger;
- configured BMS upgrade cost when a detected BMS is below 60 A;
- 15% customs duty on the amount above `CUSTOMS_THRESHOLD_RUB` for Ali listings;
- JK BMS, charger, and supply estimates for a DIY 20S cell build;
- a configured rebuild estimate for donor packs.

The primary comparison is `effective_price / Wh × 100` ₽/100 Wh. A listing must identify a battery or cell in its product title; query terms and unrelated text elsewhere on a page are not sufficient. Search cards are bounded by text length and link count to avoid scoring a whole results page as one product. Explicit mAh values are converted to Ah, impossible capacities are rejected, and `MAX_TARGET_WH` bounds outlier packs. An Ah range such as `25–120 Ah` always uses 25 Ah and cannot receive the top-value flag. A re-listing match uses title similarity, city compatibility, and a stable image URL; a lower observed price updates `prev_price` and `drop_pct`.

These are screening estimates. Listings may omit defects, chemistry, BMS ratings, delivery, or included accessories. Verify them before negotiating or buying.

## SQLite and FTS5

`db.py` applies additive migrations with `CREATE TABLE IF NOT EXISTS` and `ALTER TABLE` checks. It enables WAL and a busy timeout for the browser, API, and maintenance threads. The local file lives under `data/` and is excluded from Git.

Main tables:

- `items`: normalized listing, estimate, tags, seller, price history, image and detail metadata. `detail_pending` hides incomplete private candidates until a full-card pass; `is_rejected` keeps failed quality rescoring out of the screener without deleting the row.
- `runs`: marketplace scan status, pages, duration, and errors.
- `queries` / `query_runs`: evolving search pool and its pull history.
- `detail_queue`: prioritized full-card work.
- `items_fts`: external-content FTS5 index over title, snippet, and description, maintained by triggers.

The startup migration is additive and safe to rerun. A one-time scoring-policy migration rescores saved rows, resets only the derived UCB aggregates, preserves `query_runs` as history, and records the new telemetry start time. Before operating on a production database, stop the service or make a SQLite backup. The migration does not drop existing item or run data.

## Telemetry and UI

`GET /api/telemetry` reports host CPU and RAM, process RSS, estimated pages/hour, configured scan interval, current source/query, per-source scan status, active/mined query counts, and the five strongest query keys over the last 24 hours. The PWA applies source, private-seller, target-city, budget, and text filters client-side. Its `Торг −15%` action copies a short offer based on the listing's advertised price.

The «Экспорт для ИИ» button sends the IDs currently visible after those filters to the authenticated `POST /api/export/ai` route. The route rechecks IDs against the selected database tab and returns a versioned JSON review bundle with scoring context and a Russian analysis prompt. It uses a strict field allowlist, omits structured seller-account fields, redacts common phone numbers, emails, long numeric contacts, and links embedded in listing text, and keeps the marketplace listing URL for verification. The file is downloaded locally and is never sent to an LLM by the application.
