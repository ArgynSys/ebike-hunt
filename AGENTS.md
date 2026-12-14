# AI contributor notes

These notes apply to Codex, Claude Code, Cursor, and other coding agents working in this repository. Read this file before changing code; read `ARCHITECTURE.md` for the data flow and scoring details.

## Module map

- `server.py` — authenticated FastAPI app, APScheduler jobs, API routes, and host telemetry.
- `parser.py` — marketplace orchestration, scan progress, candidate persistence, and detail-queue priorities.
- `parsers/browser.py` — Patchright, Xvfb display, marketplace URLs, adaptive pacing, and human-operated challenge pause.
- `parsers/wb.py` — Wildberries response normalization.
- `query_miner.py` — seed queries, UCB1 selection, per-pull metrics, query mining, cooldowns, and archival.
- `filter.py` — title/description parsing and configurable energy/economic scoring.
- `db.py` — SQLite schema, additive migrations, WAL connections, listing/re-listing persistence, and FTS5.
- `workers.py` — bounded background scoring, FTS rebuild, and preview image hashing.
- `pacing.py` — pure PID-style per-marketplace request pacing.
- `static/index.html` — dark utility PWA screener and client-side filters.
- `deploy/` and `scripts/` — systemd templates and Xvfb/noVNC startup.
- `tests/` — scoring, query miner, scheduler, and re-listing behavior.

## Architecture invariants

1. Runtime search and scoring must not call paid LLM APIs. Keep extraction deterministic and local.
2. Capacity ranges always use the lower boundary. A ranged lot must never receive the top-value flag.
3. Keep request pacing bounded and adaptive per source. A detected challenge pauses that source for manual review; do not add IP rotation, automatic challenge solving, or a mechanism to evade a marketplace restriction.
4. The operator solves a challenge through the authenticated noVNC route. Never expose raw VNC/noVNC ports or weaken the UI/WebSocket token check.
5. Keep credentials, `.env`, databases, browser profiles, passwords, private IPs, and user-specific deployment paths out of tracked files and examples.
6. Preserve SQLite data with additive migrations. Do not drop or rewrite a user's database as part of routine startup.
7. Keep UI copy direct and utilitarian: no emojis, no generated filler, and no secret-bearing logs.
8. Re-listing merges must preserve observed price history and use title, city, and photo evidence. Do not merge listings from explicitly different cities.
9. A query term or category never proves a listing is a battery. Require product-title evidence and bounded single-card text; keep incomplete private candidates hidden until detail parsing finishes.
10. Keep implausible capacity/energy outliers out of the screener, convert mAh explicitly, and preserve the lower-bound rule for capacity ranges.

## Add a marketplace parser

1. Add the source key to `query_miner.SOURCES` and seed a small, source-specific term set.
2. Add a URL builder and extraction branch to `parsers/browser.py`. Keep parsing normalized to `{source, url, title, price, snippet, description, seller_type, image_url, query_id}` fields.
3. Add a pure payload normalizer under `parsers/` if the marketplace returns structured data; do not put scoring logic in the browser module.
4. Preserve `query_id` and `region` on every result so query metrics stay attributable.
5. Add a small unit test for URL construction or payload parsing. Handle timeouts and challenges as source health/cooldown states.

## Add a scoring rule

1. Put extraction in a pure helper in `filter.py`, with a test for matching and a test for a nearby non-match.
2. Make thresholds configurable in `config.py` when a user may reasonably tune them.
3. Add costs to `effective_price` before calculating ₽/100 Wh and net upgrade cost.
4. Keep range capacity conservative and avoid awarding `is_imba` when evidence is ambiguous.
5. Update `ARCHITECTURE.md` with the formula and include any new field in additive SQLite migrations and the UI if useful.

## Verification commands

```bash
pytest -q
python -m compileall -q .
ruff check .
ruff format --check .
```

Install the optional linter with `pip install -r requirements-dev.txt`. Run tests against temporary databases; never point unit tests at `data/items.db`.

## Change checklist

- Keep `.env.example` generic and safe; add new configuration there with a harmless default.
- Never commit real listing data, cookies, browser state, logs, or SQLite files.
- Keep UI filters usable on both desktop and narrow mobile widths.
- For schema changes, verify migration against an empty database and a copy of the previous schema.
- Report checks actually run and call out any live-site behavior that could not be exercised offline.
