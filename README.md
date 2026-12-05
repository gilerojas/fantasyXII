# FantasyXII Baseball

The engine behind a 12-team ESPN fantasy baseball league in the 2026 season. It pulled the league from ESPN every day, froze rosters before first pitch, joined them with MLB stats, and turned each matchup week into standings, highlights and branded carousels for the league chat. GitHub Actions ran it on a schedule; [MalliHub](https://github.com/gilerojas/mallihub), the league's website, reads what it publishes.

**Status:** the 2026 season is over and the scheduled jobs are off. The league's data (rosters, daily stats, generated tables) was removed from this repo's history to keep members' information private, so the code runs once you point it at your own league in `.env`.

Built by **Mallitalytics**.

## Setup

```bash
# Must be inside THIS folder (the one that contains pyproject.toml + fantasyxii/)
cd /path/to/FantasyXII/fantasyXII

python3 -m venv .venv
source .venv/bin/activate          # no backslash — run this line alone
pip install -U pip setuptools wheel
pip install -e .
cp .env.example .env   # then fill in ESPN credentials (+ optional MLB warehouse path)
```

**If you see `No module named fantasyxii`:** your shell is probably in the parent folder `FantasyXII/` instead of the project folder `FantasyXII/fantasyXII/`. `cd` into the inner one, or use the `fantasyxii` command after `pip install -e .` (works from any directory).

### Spring training (Mallitalytics warehouse)

If you have the Mallitalytics MLB warehouse on disk (Parquet under `mlb/2026/spring_training/pitches_enriched/` and `mlb/2026/players_registry.json`):

1. Set **`MLB_WAREHOUSE_ROOT`** in `.env` to your warehouse root (the folder that contains `mlb/2026/...`), **or** set **`MLB_SPRING_TRAINING_PITCHES_DIR`** to the full path to `pitches_enriched`.
2. Run:

```bash
fantasyxii spring-training
# optional: fantasyxii spring-training --pitches-dir /path/to/pitches_enriched --min-pa 20 --min-bf 25
# open the styled HTML in your browser (don’t preview the .html file in the editor — you’ll only see code):
fantasyxii spring-training --open
```

Primary outputs (by **fantasy team**):

| File | Contents |
|------|----------|
| `outputs/spring_training/st_fantasy_team_chart.png` | Mallitalytics-branded **3×3** chart: team totals for PA, H, HR, TB, R, OPS, K, IP, WHIP |
| `outputs/spring_training/st_fantasy_league_by_team.pdf` | One section per fantasy team: **batters** (H2H hitting stats, sorted by **PA**) and **pitchers** (IP, BF, K, WHIP, K/9, …, sorted by **BF**) |
| `.docs/spring_training_summary.md` | Short Markdown + merged team totals table |

Optional: `fantasyxii spring-training --html` writes `.docs/spring_training_report.html`. Use `--legacy-pngs` for older league-wide PNG tables. `--open` opens the PDF.

If **`.docs/league_snapshot.json`** exists (`fantasyxii league-docs`), rosters are matched **ESPN → MLB** (cache, 40-man, registry, `people/search`). **R/RBI** in ST use play-description heuristics; **SB** is rare in the feed.

## Usage

Everything goes through the CLI (after `pip install -e .` you can use either form):

```bash
# Full Monday workflow (N = ESPN matchup period; may be longer than one calendar week)
fantasyxii monday --matchup 3
# same: fantasyxii monday --week 3   # alias

# Just the matchup CSVs (team stats + matchup summary)
fantasyxii weekly --matchup 3

# Daily pipeline stages
fantasyxii daily schedule-freeze
fantasyxii daily freeze-rosters
fantasyxii daily extract-stats
# Explicit slate (e.g. after freeze_time.json rolled to the next day):
fantasyxii daily extract-stats --date 2026-03-25
fantasyxii highlights --date 2026-03-25

# Dry run (shows what would execute without writing data)
fantasyxii monday --dry-run

# Monday workflow + ordered carousel images under outputs/matchup_{N}/
fantasyxii monday --matchup 1 --skip-predictions --carousel

# Carousel only (results, standings, recap, team summary, barplots, MVP)
# By default, before MVP: rclone sync only the needed YYYY-MM folders into
# data/processed/daily_stats/ (fast local reads). Override remote with FANTASYXII_DAILY_STATS_REMOTE_BASE.
fantasyxii carousel --matchup 1
# Skip sync if you already synced (second run same machine):
# fantasyxii carousel --matchup 1 --no-sync-daily-stats
# Optional: FANTASYXII_WEB_DATA_JSON=/path/to/web_data.json
#
# Carousel builds always refresh the weekly recap + barplot PNGs with the deck footer
# (slides 03 and 05). Cumulative team summary (04) is only generated if missing so the
# pandas Styler export stays unchanged when it already exists.

# Daily highlights + league reference (needs .env)
fantasyxii highlights
fantasyxii league-docs
```

### GitHub Actions (roster freeze + daily stats)

Workflows mirror **FantasyX**: schedule freeze time, poll until first pitch and **snapshot rosters** into `data/processed/daily_rosters/`, and (optional) **extract stats + highlight PNG** the next morning via `extract_and_highlight.yml` using **yesterday’s slate date** so filenames line up with roster CSVs. Set repository secrets (`ESPN_*`, `PERSONAL_PAT`, optional `LEAGUE_YEAR`, `RCLONE_CONFIG_BASE64`). Read **[`.docs/github_workflows.md`](.docs/github_workflows.md)** for how the three workflows connect, **[`.docs/github_actions.md`](.docs/github_actions.md)** for secrets and crons, and **[`.docs/fantasyx_to_fantasyxii.md`](.docs/fantasyx_to_fantasyxii.md)** if you are porting from FantasyX or cloning the pattern for another league.

## Project Structure

```
fantasyXII/
├── fantasyxii/           # Python package (flat — no src/ indirection)
│   ├── __main__.py       # CLI: python -m fantasyxii <command>
│   ├── config.py         # Centralized paths, categories, colors, league settings
│   ├── espn_client.py    # ESPN API connection
│   ├── pipeline/         # Orchestration: daily stages, weekly extraction, Monday workflow
│   ├── stats/            # Data analysis: records, reports, highlights, z-score sim
│   ├── viz/              # PNG rendering: branding, barplots, summaries, predictions
│   └── helpers/          # Small utilities: dates, matchups, player mapping
├── data/raw/             # ADP rankings, reference files
├── data/processed/       # Pipeline outputs (by week/month)
├── outputs/              # Generated PNGs
├── logs/                 # Execution logs
├── .docs/                # League rosters & draft (from `league-docs`)
├── notebooks/            # Exploration & prototyping
└── tests/                # Core logic tests
```

## Output Locations

| Output | Path |
|--------|------|
| Frozen rosters | `data/processed/daily_rosters/` |
| Daily stats | `data/processed/daily_stats/` |
| Weekly team stats | `data/processed/weekly_team_stats/` |
| Matchup summaries | `data/processed/weekly_summaries/` |
| Prediction CSVs | `data/processed/weekly_predictions_csv/` |
| Weekly records | `data/processed/records/` |
| Generated PNGs | `outputs/` |
| Matchup carousel (ordered slides) | `outputs/matchup_{N}/` (`01_results.png` … `06_mvp.png`) |
| League docs (MD + JSON) | `.docs/` |
| Spring training (team chart + PDF) | `outputs/spring_training/st_fantasy_team_chart.png`, `st_fantasy_league_by_team.pdf` + `.docs/spring_training_summary.md` |

---

*Mallitalytics · FantasyXII 2026*
