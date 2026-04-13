"""Prototype replacement carousel builder under New_Viz_Test."""

from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import pandas as pd

PROJECT_PACKAGE_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_PACKAGE_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_PACKAGE_ROOT))

from fantasyxii.config import PROJECT_ROOT, WEEKLY_STATS_DIR, WEEKLY_TABLE_IMAGES_DIR, setup_logging
from fantasyxii.helpers.matchup_dates import dates_inclusive, matchup_date_range
from fantasyxii.io.remote_data import (
    default_local_web_data_path,
    load_daily_stats_for_dates,
    load_web_data_json,
    sync_daily_stats_for_dates,
)
from fantasyxii.stats.matchup_mvp import pick_matchup_mvp_top3
from fantasyxii.viz.team_summary import main as team_summary_main

from New_Viz_Test.renderers.slides import (
    render_mvp_slide,
    render_performance_slide,
    render_results_slide,
    render_standings_slide,
    render_summary_slide,
)

log = setup_logging("new_viz_test")

PROTOTYPE_ROOT = PROJECT_ROOT / "New_Viz_Test"
PROTOTYPE_OUTPUT_DIR = PROTOTYPE_ROOT / "outputs"
TOTAL_SLIDES = 5


def infer_latest_completed_matchup_from_disk() -> int | None:
    week_numbers: list[int] = []
    if not WEEKLY_STATS_DIR.exists():
        return None
    for file in WEEKLY_STATS_DIR.glob("week_*_team_stats.csv"):
        match = re.search(r"week_(\d+)_team_stats\.csv", file.name)
        if match:
            week_numbers.append(int(match.group(1)))
    return max(week_numbers) if week_numbers else None


def _weekly_stats_path(matchup: int) -> Path:
    return WEEKLY_STATS_DIR / f"week_{matchup:02d}_team_stats.csv"


def _resolve_web_data_local(web_data_local: Path | None = None) -> Path | None:
    if web_data_local and web_data_local.is_file():
        return web_data_local
    env_local = os.getenv("FANTASYXII_WEB_DATA_JSON")
    if env_local:
        candidate = Path(env_local).expanduser()
        if candidate.is_file():
            return candidate
    candidate = default_local_web_data_path()
    return candidate if candidate.is_file() else None


def _resolve_summary_source(dest: Path, matchup: int) -> Path:
    """Use the existing cumulative summary PNG when available; generate only if needed."""
    existing = WEEKLY_TABLE_IMAGES_DIR / "team_summary_cumulative.png"
    if existing.is_file():
        return existing
    generated = dest / "_summary_source.png"
    team_summary_main(output_path=str(generated), week=matchup)
    return generated


def build_prototype_carousel(
    matchup: int | None = None,
    *,
    out_dir: Path | None = None,
    web_data_local: Path | None = None,
    skip_mvp: bool = False,
    sync_daily_stats: bool = True,
) -> list[Path]:
    if matchup is None:
        matchup = infer_latest_completed_matchup_from_disk()
    if matchup is None:
        raise ValueError("Could not determine matchup. Pass --matchup N or generate weekly stats first.")

    weekly_csv = _weekly_stats_path(matchup)
    if not weekly_csv.is_file():
        raise FileNotFoundError(f"Missing weekly stats CSV: {weekly_csv}")

    dest = out_dir or (PROTOTYPE_OUTPUT_DIR / f"matchup_{matchup}")
    dest.mkdir(parents=True, exist_ok=True)
    start, end = matchup_date_range(matchup)
    log.info("Prototype carousel matchup %d date range %s → %s", matchup, start, end)

    local_override = _resolve_web_data_local(web_data_local)
    web_data = load_web_data_json(local_path=local_override)
    weekly_df = pd.read_csv(weekly_csv)
    log.info(
        "Loaded prototype inputs (matchups=%d, standings=%d, weekly rows=%d)",
        len(web_data.get("matchups", [])),
        len(web_data.get("standings", [])),
        len(weekly_df),
    )

    bat_top3: list[dict] = []
    pit_top3: list[dict] = []
    if not skip_mvp:
        dates = dates_inclusive(start, end)
        if sync_daily_stats:
            log.info("Syncing daily_stats locally for prototype MVP (%d dates)", len(dates))
            if not sync_daily_stats_for_dates(dates):
                log.warning("Prototype daily_stats sync failed — continuing with available local/remote data")
        bat_df, pit_df = load_daily_stats_for_dates(dates)
        if not bat_df.empty or not pit_df.empty:
            bat_top3, pit_top3 = pick_matchup_mvp_top3(bat_df, pit_df)
            log.info("Prototype MVP pools ready (bat=%d, pit=%d)", len(bat_top3), len(pit_top3))
        else:
            log.warning("Prototype MVP has no daily stats for matchup %d", matchup)
    else:
        log.info("Prototype MVP skipped (--skip-mvp)")

    summary_source = _resolve_summary_source(dest, matchup)

    slide_paths = [
        dest / "01_results.png",
        dest / "02_standings.png",
        dest / "03_team_summary.png",
        dest / "04_performance.png",
        dest / "05_mvp.png",
    ]
    render_results_slide(web_data, matchup, slide_paths[0], slide_idx=1, slide_total=TOTAL_SLIDES)
    render_standings_slide(web_data, matchup, slide_paths[1], slide_idx=2, slide_total=TOTAL_SLIDES)
    render_summary_slide(summary_source, matchup, slide_paths[2], slide_idx=3, slide_total=TOTAL_SLIDES)
    render_performance_slide(weekly_df, web_data, matchup, slide_paths[3], slide_idx=4, slide_total=TOTAL_SLIDES)
    render_mvp_slide(bat_top3, pit_top3, matchup, slide_paths[4], slide_idx=5, slide_total=TOTAL_SLIDES)
    return slide_paths


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Build the New_Viz_Test replacement carousel prototype")
    parser.add_argument("--matchup", "--week", type=int, dest="matchup", default=None, metavar="N")
    parser.add_argument("--out", type=str, default=None, help="Output directory (default: New_Viz_Test/outputs/matchup_{N}/)")
    parser.add_argument("--skip-mvp", action="store_true", help="Skip MVP data load and render empty MVP sections")
    parser.add_argument(
        "--no-sync-daily-stats",
        action="store_true",
        help="Do not rclone sync daily_stats before MVP aggregation",
    )
    parser.add_argument(
        "--web-data-local",
        type=str,
        default=None,
        help="Optional local override for web_data.json",
    )
    return parser.parse_args()


def main() -> None:
    args = _parse_args()
    build_prototype_carousel(
        matchup=args.matchup,
        out_dir=Path(args.out).expanduser() if args.out else None,
        web_data_local=Path(args.web_data_local).expanduser() if args.web_data_local else None,
        skip_mvp=args.skip_mvp,
        sync_daily_stats=not args.no_sync_daily_stats,
    )


if __name__ == "__main__":
    main()
