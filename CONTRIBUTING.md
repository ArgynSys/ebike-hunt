# Contributing

Issues and pull requests are welcome for parsers, scoring, reliability, accessibility, and deployment. Please describe the observed behavior, include a small reproducible example where possible, and avoid attaching account data or private listing histories.

## Local workflow

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
pip install -r requirements-dev.txt
cp .env.example .env
pytest -q
python -m compileall -q .
ruff check .
```

Use a temporary SQLite database in tests. Do not run unit tests against a production database. Live marketplace checks should be paced, performed with a test account only when the marketplace permits them, and stopped when a challenge or restriction appears.

## Working with `AGENTS.md`

Read `AGENTS.md` before asking a coding agent to make changes. It maps the modules, documents invariants, and gives focused guides for parser and scoring work. Keep it current when moving entry points, changing data ownership, adding a new cost term, or changing the verification workflow. `CLAUDE.md` is an identical copy for tools that only load that filename.

When using Codex, Claude Code, Cursor, or another assistant:

1. Provide the task and ask it to follow `AGENTS.md` and `ARCHITECTURE.md`.
2. Ask it to add focused tests with behavioral changes.
3. Review any database migration, marketplace request pacing, and secret/config changes before merging.
4. Do not provide `.env`, browser profiles, production databases, passwords, or access tokens as prompt context.

## Parser and scoring changes

Follow the step-by-step guides in `AGENTS.md`. Keep a marketplace adapter focused on URL construction and extraction. Keep normalization and economic rules in `filter.py`, and preserve query identifiers through the scan pipeline.

## Open roadmap

- Docker Compose with Xvfb, Patchright, and noVNC in a maintainable deployment profile.
- Additional marketplace adapters with per-source pacing and parser fixtures.
- Broader image-hash fixtures and threshold tuning for cross-post matching across changed photo URLs.
- Optional notification plugins with documented local configuration.
- Better delivery, dimensions, chemistry, and seller metadata from full listing cards.
- A separate read-only query-performance view with exportable anonymized metrics.

The current image worker stores a difference hash and image dimensions and uses them with title/city similarity to merge likely re-posts. Broader fixture coverage and threshold tuning are good community contributions.

## Pull request expectations

- Include tests for changed logic and update relevant documentation.
- Keep migrations additive and preserve local history.
- Keep secrets, live database content, cookies, browser state, private addresses, and user-specific paths out of commits.
- Use a concise description of the behavior change and checks performed.
