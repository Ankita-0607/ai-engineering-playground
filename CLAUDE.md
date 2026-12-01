# Repo conventions

- Python 3.11+. All Claude calls go through `common.LLM` (never instantiate `anthropic.Anthropic()` in project code) so cost/latency are tracked.
- Route by tier (`smart` / `balanced` / `fast`), not hard-coded model IDs.
- Each project folder: `README.md` (concept → architecture → run → results table → Manager's Lens), code, and offline tests using `tests/fakes.py`.
- Tests must pass without an API key. Live runs write logs to `.runs/` (gitignored).
- Report only measured numbers in READMEs and articles.
- `make check` (ruff + pytest) must pass before commit.
