# GitHub Actions — roster freeze (FantasyX parity)

Production automation for **schedule freeze time** and **poll + freeze rosters**, matching the behavior refined in **FantasyX** (`FantasyX_baseb25/.github/workflows/` on your machine). Daily game stats and highlight PNGs are **not** run here; those live in the Mallitalytics MLB project.

## Workflows

| Workflow | File | Cron (UTC) | Intent |
|----------|------|------------|--------|
| Schedule Freeze Time | `.github/workflows/schedule-freeze-time.yml` | `0 13 * * *` | Earliest MLB first pitch **today or, if today is an off-day, the next 7 calendar days** (America/Santo_Domingo) + 1 min → `data/processed/freeze_time.json` with `processed: false`, commit + push |
| Poll and Freeze Rosters | `.github/workflows/poll-and-freeze-rosters.yml` | `0,30 15-23 * * *` | If `processed` is false, **`date` in JSON equals today (America/Santo_Domingo)**, and `now >= freeze_time` (UTC), run freeze once; then optional rclone, `processed: true`, commit. The **date gate** stops stale `freeze_time.json` from writing `rosters_YYYY-MM-DD.csv` on the wrong calendar day when the workflow runs many times per day. |

Cron comments in the YAML use **America/Santo_Domingo** as the reference (UTC−4 standard time). GitHub’s `schedule` is always **UTC**; adjust crons when DST rules matter.

## Repository secrets

Configure these in **Settings → Secrets and variables → Actions**:

| Secret | Required | Purpose |
|--------|----------|---------|
| `ESPN_LEAGUE_ID` | Yes | Fantasy league ID (digits only) |
| `ESPN_S2` | Yes* | Private league cookie |
| `ESPN_SWID` | Yes* | Private league cookie |
| `PERSONAL_PAT` | No* | Optional PAT with `contents: write`. Checkout uses `secrets.PERSONAL_PAT` when set, otherwise **`GITHUB_TOKEN`**. Omit if your default branch allows Actions to push; add if **branch protection** blocks the default token. |
| `LEAGUE_YEAR` | No | Season year for `espn_api` (defaults to `fantasyxii.config.LEAGUE_YEAR`) |
| `RCLONE_CONFIG_BASE64` | No | Base64-encoded `rclone.conf`; if unset, the rclone step is skipped |

\*Public leagues may work without `ESPN_S2` / `ESPN_SWID`; keep them for private leagues.

## Outputs

- `data/processed/freeze_time.json` — `date`, `freeze_time` (ISO with offset), `processed`
- `data/processed/daily_rosters/YYYY-MM/rosters_YYYY-MM-DD.csv` — one row per rostered player with `team_id`, `team_name`, `team_abbrev`, `espn_id`, slots, etc.

## Line-by-line parity vs FantasyX (intentional differences)

| Topic | FantasyX | FantasyXII |
|-------|----------|------------|
| Install | `requirements.txt` + `pip install -e .` | `pip install -e .` only (`pyproject.toml` deps) |
| Schedule script | `python src/fantasyx/pipeline/schedule_freeze_time.py` | `python -m fantasyxii daily schedule-freeze` |
| Freeze script | `python src/fantasyx/pipeline/freeze_rosters.py` | `python -m fantasyxii daily freeze-rosters` |
| Roster directory | `data/processed/daily_rosters_excels/` | `data/processed/daily_rosters/` |
| rclone remote path | `mallitalytics:FantasyX/data/processed/daily_rosters_excels/` | `mallitalytics:FantasyXII/data/processed/daily_rosters/` (change in YAML if your remote differs) |
| Gate script output | `::set-output` (deprecated) | `GITHUB_OUTPUT` file |
| Action versions | checkout@v3, setup-python@v4 | checkout@v4, setup-python@v5 |
| `extract_and_highlight.yml` | Present | **Not ported** — MLB project owns daily stats / highlights |

## Local commands

```bash
cd /path/to/fantasyXII/fantasyXII
source .venv/bin/activate
fantasyxii daily schedule-freeze
fantasyxii daily freeze-rosters
```

`freeze-rosters` requires `now >= freeze_time` and, outside GitHub Actions, within **600 minutes** after `freeze_time` (local guard). In Actions, `GITHUB_ACTIONS=true` disables only the upper bound so a late poll can still freeze.

## First-time setup

1. Run **Schedule Freeze Time** once (`workflow_dispatch` or wait for cron) so `freeze_time.json` exists **or** run `fantasyxii daily schedule-freeze` locally and commit.
2. **Poll and Freeze Rosters** will no-op until `processed` is false and UTC time passes `freeze_time`.
