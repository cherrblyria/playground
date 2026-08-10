# AGENTS.md

Single-file repo: `pjskCardsDownloader.py` downloads Project Sekai card art from [sekai.best](https://sekai.best). No tests, no CI, no dependencies.

## Run

- Python 3 stdlib only — no venv/pip needed: `python3 pjskCardsDownloader.py [OUTPUT_DIR] [-c N] [--limit N]`
- Nix dev shell (`nix develop`) provides `python3`; it's optional since the script runs on any stock Python 3.
- Default output is `~/Wallpapers/PJSK` (outside the repo). It writes thousands of PNGs, so never run it with an output dir inside the repo.
- The docstring's `scripts/downloadCards.py` path is stale; the real file is at the repo root.
- It's resumable/idempotent: already-downloaded files are skipped. A 404 means the asset isn't uploaded yet (common for new cards) — just re-run later.
- Use `--limit N` for quick smoke tests.
