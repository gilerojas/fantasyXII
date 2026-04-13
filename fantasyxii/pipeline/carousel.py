"""
Build ordered matchup carousel images under outputs/matchup_{N}/.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from fantasyxii.config import DAILY_STATS_DIR, PROJECT_ROOT, WEEKLY_STATS_DIR, setup_logging
from fantasyxii.helpers.matchup_dates import dates_inclusive, matchup_date_range
from fantasyxii.io.remote_data import (
    default_local_web_data_path,
    load_daily_stats_for_dates,
    load_web_data_json,
    sync_daily_stats_for_dates,
)
from fantasyxii.stats.matchup_mvp import pick_matchup_mvp_top3
from fantasyxii.viz.matchup_carousel import build_carousel_images, matchup_output_dir

log = setup_logging("carousel")


def infer_latest_completed_matchup_from_disk() -> int | None:
    """Largest N with week_NN_team_stats.csv on disk."""
    week_numbers: list[int] = []
    if not WEEKLY_STATS_DIR.exists():
        return None
    for f in WEEKLY_STATS_DIR.glob("week_*_team_stats.csv"):
        m = re.search(r"week_(\d+)_team_stats\.csv", f.name)
        if m:
            week_numbers.append(int(m.group(1)))
    return max(week_numbers) if week_numbers else None


def main(
    matchup: int | None = None,
    *,
    out_dir: Path | None = None,
    web_data_local: Path | None = None,
    skip_mvp: bool = False,
    sync_daily_stats: bool = True,
    export_web_first: bool = False,
) -> list[Path]:
    if matchup is None:
        matchup = infer_latest_completed_matchup_from_disk()
    if matchup is None:
        raise ValueError("Could not determine matchup: pass --matchup N or generate weekly stats first.")

    start, end = matchup_date_range(matchup)
    log.info("Matchup %d date range %s → %s", matchup, start, end)

    if export_web_first:
        from fantasyxii.pipeline.export_web import main as export_web

        export_web(out_dir=str(PROJECT_ROOT), daily_stats_dir=str(DAILY_STATS_DIR))
        web_path = PROJECT_ROOT / "web_data.json"
        with open(web_path) as f:
            web_data = json.load(f)
        log.info(
            "Loaded web_data from fresh ESPN export (%s): matchups=%d, standings=%d",
            web_path,
            len(web_data.get("matchups", [])),
            len(web_data.get("standings", [])),
        )
    else:
        local_override = web_data_local
        if local_override is None:
            env_local = os.getenv("FANTASYXII_WEB_DATA_JSON")
            if env_local:
                local_override = Path(env_local).expanduser()
            elif default_local_web_data_path().is_file():
                local_override = default_local_web_data_path()

        web_data = load_web_data_json(
            local_path=local_override if local_override and local_override.is_file() else None
        )
        log.info(
            "Loaded web_data (matchups=%d, standings=%d)",
            len(web_data.get("matchups", [])),
            len(web_data.get("standings", [])),
        )

    bat_top3: list | None = None
    pit_top3: list | None = None
    mvp_daily_loaded = False
    if not skip_mvp:
        dr = dates_inclusive(start, end)
        if sync_daily_stats:
            log.info(
                "Syncing daily_stats from remote for %d distinct month(s) covering %d slate dates",
                len({d[:7] for d in dr}),
                len(dr),
            )
            if not sync_daily_stats_for_dates(dr):
                log.warning(
                    "daily_stats rclone sync failed or rclone missing — "
                    "loading may use slower per-file remote reads"
                )
        log.info("Loading daily stats for %d slate dates (local files preferred)", len(dr))
        bat, pit = load_daily_stats_for_dates(dr)
        log.info("Daily stats rows: batting=%d, pitching=%d", len(bat), len(pit))
        mvp_daily_loaded = not (bat.empty and pit.empty)
        if not mvp_daily_loaded:
            log.warning("No daily batting/pitching rows for matchup %d — MVP slide will explain missing data", matchup)
        else:
            bat_top3, pit_top3 = pick_matchup_mvp_top3(bat, pit)
            if bat_top3:
                log.info("Top batter: %s", bat_top3[0].get("player_name"))
            if pit_top3:
                log.info("Top pitcher: %s", pit_top3[0].get("player_name"))
    else:
        log.info("Skipping MVP aggregation (--skip-mvp)")

    dest = out_dir or matchup_output_dir(matchup)
    return build_carousel_images(
        matchup=matchup,
        web_data=web_data,
        bat_top3=bat_top3,
        pit_top3=pit_top3,
        out_dir=dest,
        mvp_skip_aggregate=skip_mvp,
        mvp_daily_loaded=mvp_daily_loaded,
    )
