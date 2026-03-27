# GitHub Actions — roster freeze (FantasyX parity)

**See also:** **[`github_workflows.md`](github_workflows.md)** (how the three workflows connect over a day) and **[`fantasyx_to_fantasyxii.md`](fantasyx_to_fantasyxii.md)** (porting and standardization).

Production automation for **schedule freeze time**, **poll + freeze rosters**, and **extract stats + highlights** (next-morning run), matching **FantasyX** (`FantasyX_baseb25/.github/workflows/` on your machine). The extract workflow uses **yesterday’s slate date** in America/Santo_Domingo so outputs stay aligned with roster CSVs after `freeze_time.json` rolls forward.

## Workflows

| Workflow | File | Cron (UTC) | Intent |
|----------|------|------------|--------|
| Schedule Freeze Time | `.github/workflows/schedule_freeze_time.yml` | `0 13 * * *` | Earliest **regular-season** first pitch (`gameTypes=R` on Stats API — **not** spring training) today or in the next 7 local calendar days + 1 min → `freeze_time.json`, commit + push |
| Poll and Freeze Rosters | `.github/workflows/poll_and_freeze_rosters.yml` | `0,30 15-23 * * *` | If `processed` is false, **`date` in JSON equals today (America/Santo_Domingo)**, and `now >= freeze_time` (UTC), run freeze once; then optional rclone, `processed: true`, commit. The **date gate** stops stale `freeze_time.json` from writing `rosters_YYYY-MM-DD.csv` on the wrong calendar day when the workflow runs many times per day. |
| Extract Stats and Generate Highlights | `.github/workflows/extract_and_highlight.yml` | `0 10 * * *` | Compute **yesterday** (America/Santo_Domingo) as the stats slate; run `daily extract-stats --date` and `highlights --date`; commit `data/processed/daily_stats/`, `outputs/highlight_tables/`, optional `mlb_id_cache.json`; optional rclone to `mallitalytics:FantasyXII/...`. **Does not** read `freeze_time.json` for the slate date (that file is already “today” after the morning schedule job). |

Cron comments in the YAML use **America/Santo_Domingo** as the reference (UTC−4 standard time). GitHub’s `schedule` is always **UTC**; adjust crons when DST rules matter.

## Local Git vs Actions (avoid “divergent branches” on pull)

Workflows **commit and push to `main`** (`freeze_time.json`, rosters, stats). Your machine also commits, so `main` and `origin/main` often **diverge**. Git 2.27+ then refuses a plain `git pull` until you choose merge vs rebase.

**Recommended for this repo** (replay your work on top of what Actions pushed):

```bash
cd /path/to/fantasyXII
git config pull.rebase true
git config rebase.autoStash true   # optional: stash dirty tree during pull
```

Use `--global` on `pull.rebase` if you want that default for all repositories. After that, **`git pull`** and VS Code **Sync** / **Pull** should rebase instead of failing.

**Habit:** `git pull` before you start editing, then commit and `git push`. If you already diverged: `git pull --rebase origin main`, resolve any conflicts, then `git push`.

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
- `data/processed/daily_stats/YYYY-MM/batting_YYYY-MM-DD.csv`, `pitching_YYYY-MM-DD.csv` — box-score lines for rostered players (slate date in filename)
- `outputs/highlight_tables/top_performers_YYYY-MM-DD.png` — top batters/pitchers table image for that slate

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
| `extract_and_highlight.yml` | Present | Same filename; FantasyXII adds **commit** of stats/PNGs to the repo, optional rclone skip if secret unset, and explicit `--date` = **yesterday** (Santo Domingo) instead of `jq` on `freeze_time.json` |

## Local commands

```bash
cd /path/to/fantasyXII/fantasyXII
source .venv/bin/activate
fantasyxii daily schedule-freeze
fantasyxii daily freeze-rosters
# Same day (uses freeze_time.json):
fantasyxii daily extract-stats
fantasyxii highlights
# Or explicit slate (e.g. next-day / backfill):
fantasyxii daily extract-stats --date 2026-03-25
fantasyxii highlights --date 2026-03-25
# Backfill with a different roster file + local MLB warehouse feeds (no Stats API):
fantasyxii daily extract-stats --date 2026-03-25 --roster-date 2026-03-26 --warehouse-dir /path/to/regular_season/raw
```

`freeze-rosters` requires `now >= freeze_time` and, outside GitHub Actions, within **600 minutes** after `freeze_time` (local guard). In Actions, `GITHUB_ACTIONS=true` disables only the upper bound so a late poll can still freeze.

## First-time setup

1. Run **Schedule Freeze Time** once (`workflow_dispatch` or wait for cron) so `freeze_time.json` exists **or** run `fantasyxii daily schedule-freeze` locally and commit.
2. **Poll and Freeze Rosters** will no-op until `processed` is false and UTC time passes `freeze_time`.
