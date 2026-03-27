# FantasyX → FantasyXII — transition notes

This document standardizes what was carried over from **FantasyX** (`FantasyX_baseb25` on disk), what changed on purpose, and how to repeat the pattern for a **next** league (e.g. FantasyXIII) with minimal friction.

## Goals of the port

1. **Same operational model** — Three GitHub workflows, same filenames and order: schedule freeze → poll/freeze rosters → extract + highlights.
2. **Same mental model for the league** — Slate date on rosters, freeze at first pitch + 1 minute (regular season only), daily stats tied to rostered players.
3. **Less fragile automation** — Clearer gates, safer defaults for secrets and uploads, and documentation so the next port is mostly “rename + config + paths.”

## What stayed the same (core)

| Area | Convention |
| --- | --- |
| Workflow count & names | `schedule_freeze_time.yml`, `poll_and_freeze_rosters.yml`, `extract_and_highlight.yml` |
| Pipeline stages | (1) compute freeze time → JSON, (2) poll until freeze → roster CSV, (3) next morning → stats + highlight |
| Timezone reference | America/Santo_Domingo in comments; GitHub `schedule` is always UTC |
| Secrets shape | `ESPN_LEAGUE_ID`, `ESPN_S2`, `ESPN_SWID`, optional `PERSONAL_PAT`, `LEAGUE_YEAR`, `RCLONE_CONFIG_BASE64` |
| Optional Drive sync | rclone remote path per league (FantasyX vs FantasyXII folder on `mallitalytics:`) |

## What changed (package & commands)

| Topic | FantasyX | FantasyXII |
| --- | --- | --- |
| Layout | `src/fantasyx/...` scripts | Package **`fantasyxii`** at repo root (`fantasyxii/`), `pyproject.toml` |
| Install in CI | `requirements.txt` + editable | **`pip install -e .`** only |
| CLI entry | `python src/fantasyx/pipeline/...py` | **`python -m fantasyxii daily ...`** / **`fantasyxii`** |
| Roster output dir | `daily_rosters_excels/` | **`daily_rosters/`** |
| Poll gate | Time + `processed` only | **+ slate `date` must equal today** (Santo Domingo) to avoid wrong-day CSVs |
| Actions output | `::set-output` | **`GITHUB_OUTPUT`** |
| Checkout token | `PERSONAL_PAT` only | **`PERSONAL_PAT \|\| github.token`** |
| Extract slate in CI | `jq` on `freeze_time.json` date | **Yesterday** (Santo Domingo) + `--date` on CLI |
| Extract in repo | Not committed in FantasyX flow | **Stats + PNG committed** (`git add -f` where `.gitignore` blocks artifacts) |
| rclone | Always attempted in some steps | **Skipped** if `RCLONE_CONFIG_BASE64` unset |
| Stats CSVs | MLB-centric rows | **Fantasy columns** on batting/pitching: `fantasy_team_*`, `espn_id` |
| Backfill / offline | N/A in repo | **`--roster-date`**, **`--warehouse-dir`** on `extract-stats` for local `*_feed_live.json.gz` |

## Mapping old scripts → new commands

| FantasyX (example) | FantasyXII |
| --- | --- |
| `schedule_freeze_time.py` | `fantasyxii daily schedule-freeze` |
| `freeze_rosters.py` | `fantasyxii daily freeze-rosters` |
| `extract_daily_stats.py` | `fantasyxii daily extract-stats` (+ optional `--date`, `--roster-date`, `--warehouse-dir`) |
| `highlight_top_performers.py` | `fantasyxii highlights` (+ optional `--date`, `--roster-date`) |

## Checklist for the next league (FantasyXIII, etc.)

Use this as a copy-paste guide when duplicating the project.

1. **Repository**
   - Clone or template from FantasyXII.
   - Rename package (e.g. `fantasyxiii`), update `pyproject.toml` `name` / `[project.scripts]`.
2. **League identity**
   - `fantasyxii.config` (or equivalent): `LEAGUE_YEAR`, ESPN league id defaults if any.
   - `.env` / GitHub Secrets: `ESPN_LEAGUE_ID`, cookies, optional `LEAGUE_YEAR`.
3. **GitHub**
   - Same three workflow files; search-replace remote paths (e.g. `FantasyXII` → `FantasyXIII` in rclone destinations).
   - Re-apply secrets on the new repo.
   - If `main` is protected, set **`PERSONAL_PAT`** with `contents: write`.
4. **Docs**
   - Replace league-specific references in `.docs` generated files via `fantasyxii league-docs`.
   - Keep **`github_workflows.md`** / **`github_actions.md`** pattern; only adjust paths and remote names if needed.
5. **Smoke test**
   - `workflow_dispatch` schedule freeze → confirm `freeze_time.json`.
   - After a slate, confirm `rosters_*.csv` then extract/highlight workflow or local CLI.

## Friction we already removed (keep for the next port)

- **Divergent `main`:** document `pull.rebase` for humans + bots sharing `main` (see `github_actions.md`).
- **Extract date vs freeze JSON:** CI extract must not use today’s `freeze_time.json` date for stats; use **yesterday** or explicit `--date`.
- **`.gitignore` vs CI commit:** use **`git add -f`** for intentional artifacts in Actions (stats, PNGs, cache).
- **Late first pitch:** either widen poll cron into late evening (UTC) or rely on manual dispatch / local freeze.

## Later: folder structure / monorepo

A possible evolution is **one org repo** with `leagues/fantasyxii/`, `leagues/fantasyxiii/`, shared `fantasy_core/` for daily pipeline helpers. That is intentionally **out of scope** here; this document assumes **one league per repo** like FantasyXII today. When you split or merge repos, keep the **three workflow files** and the **stage names** stable so automation and docs stay portable.

## Related

- **[`github_workflows.md`](github_workflows.md)** — End-to-end flow and diagram.
- **[`github_actions.md`](github_actions.md)** — Secrets, crons, parity table, local commands.
