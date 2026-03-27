# GitHub workflows — daily automation

This page describes **how the three workflows fit together** over a typical slate day. For secrets, file paths, and the FantasyX parity table, see **[`github_actions.md`](github_actions.md)**.

## The three-step model

FantasyXII follows the same automation story as **FantasyX**: schedule the freeze, poll until first pitch and freeze rosters, then (next morning) extract box-score stats and build highlight PNGs.

```mermaid
flowchart LR
  subgraph morning1 [Morning ~9h local]
    A[schedule_freeze_time.yml]
  end
  subgraph daytime [Daytime polling]
    B[poll_and_freeze_rosters.yml]
  end
  subgraph morning2 [Next morning ~6h local]
    C[extract_and_highlight.yml]
  end
  A -->|"freeze_time.json"| B
  B -->|"rosters_*.csv"| C
  A -->|"JSON rolls to today"| C
```

| Order | Workflow file | Role |
| --- | --- | --- |
| 1 | [`schedule_freeze_time.yml`](../.github/workflows/schedule_freeze_time.yml) | Writes **`freeze_time.json`**: slate `date`, `freeze_time` (earliest regular-season first pitch + 1 min), `processed: false`. Commits and pushes. |
| 2 | [`poll_and_freeze_rosters.yml`](../.github/workflows/poll_and_freeze_rosters.yml) | Every 30 minutes in the configured UTC window: if not processed, **slate date equals today** (America/Santo_Domingo), and UTC now ≥ freeze time → snapshot rosters, optional rclone, set `processed: true`, commit. |
| 3 | [`extract_and_highlight.yml`](../.github/workflows/extract_and_highlight.yml) | Computes **yesterday’s** slate date in America/Santo_Domingo, runs extract + highlights with explicit `--date`, commits artifacts (with `git add -f` where `.gitignore` applies), optional rclone. |

**Why extract uses “yesterday”:** After workflow 1 runs, `freeze_time.json` already describes **today’s** slate. Stats and PNGs must target the **previous calendar day’s** games so filenames match `rosters_YYYY-MM-DD.csv` from the prior freeze.

## Typical timeline (reference timezone)

Cron values are **UTC** in YAML; comments use **America/Santo_Domingo** as the human reference.

1. **~9:00 AM local** — Schedule freeze time updates `freeze_time.json` for today’s (or next slate’s) games.
2. **~11:00 AM–7:30 PM local** — Poll job may freeze rosters once conditions are met.
3. **~6:00 AM local (next calendar day)** — Extract stats for **yesterday** and generate the highlight image.

**Limitation:** If the only game that day starts **after** the last poll slot (e.g. 8:00 PM with polls ending 7:30 PM local), the freeze may not run from schedule alone; use **`workflow_dispatch`** on poll/freeze or extend the cron window in YAML.

## What gets written to the repo

- **`data/processed/freeze_time.json`** — Source of truth for “when” and “which slate date” for the poll job.
- **`data/processed/daily_rosters/YYYY-MM/rosters_YYYY-MM-DD.csv`** — One row per rostered player (fantasy team + `espn_id`, `pro_team`, etc.).
- **`data/processed/daily_stats/YYYY-MM/batting_*.csv`**, **`pitching_*.csv`** — Box-score lines for rostered players, including fantasy team columns (`fantasy_team_id`, `fantasy_team_name`, `fantasy_team_abbrev`, `espn_id`) where extract has roster data.
- **`outputs/highlight_tables/top_performers_YYYY-MM-DD.png`** — Branded top batters/pitchers table.

Optional: **`data/processed/mlb_id_cache.json`** may be updated when resolving ESPN → MLB ids.

## Manual runs

All three workflows support **`workflow_dispatch`** in GitHub Actions → Run workflow.

## Local backfill and warehouse feeds

When you need a slate that CI missed, or you want to read **local** MLB live feeds instead of the Stats API:

```bash
cd /path/to/fantasyXII/fantasyXII
source .venv/bin/activate

fantasyxii daily extract-stats \
  --date YYYY-MM-DD \
  --roster-date YYYY-MM-DD \
  --warehouse-dir /path/to/.../regular_season/raw
```

`--warehouse-dir` must contain files named `game_*_YYYYMMDD_feed_live.json.gz` for the stats `--date`. `--roster-date` is used when the roster CSV for the stats date does not exist (e.g. no freeze on opening night) but a nearby day’s roster is a good proxy.

```bash
fantasyxii highlights --date YYYY-MM-DD
# optional: --roster-date if stats lack embedded fantasy columns (older files)
```

## Git and Actions on the same branch

Workflows push commits to **`main`**. If you also commit locally, use **`git pull --rebase`** (see **[Local Git vs Actions](github_actions.md#local-git-vs-actions-avoid-divergent-branches-on-pull)** in `github_actions.md`) so pulls do not fail with “divergent branches.”

## Related

- **[`github_actions.md`](github_actions.md)** — Secrets table, parity vs FantasyX, local CLI commands, first-time setup.
