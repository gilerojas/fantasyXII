"""
FantasyXII – Monday Workflow Orchestrator

Runs the full matchup-period pipeline with a single command. Includes per-step
wall-clock timing and a --dry-run flag.

Usage: python -m fantasyxii monday [--matchup N] [--dry-run] [--skip-*]
"""

import time

from fantasyxii.config import LEAGUE_NAME, setup_logging

log = setup_logging("monday")


def _timed(label: str, fn, *args, **kwargs):
    log.info("Start: %s", label)
    t0 = time.perf_counter()
    result = fn(*args, **kwargs)
    log.info("Done:  %s (%.1fs)", label, time.perf_counter() - t0)
    return result


def run(
    week: int | None = None,
    skip_stats: bool = False,
    skip_visuals: bool = False,
    skip_predictions: bool = False,
    skip_export: bool = False,
    dry_run: bool = False,
    carousel: bool = False,
) -> None:
    print(f"\n=== {LEAGUE_NAME} Monday Workflow ===\n")
    if dry_run:
        print("[DRY RUN] No data will be written.\n")

    done: list[str] = []

    # 1. Stats
    if not skip_stats:
        if dry_run:
            print("Step 1: [DRY RUN] Would generate weekly stats")
        else:
            from fantasyxii.pipeline.weekly import main as gen_stats
            _timed("Weekly stats extraction", gen_stats, week=week)
        done.append("Weekly stats")
    else:
        print("Step 1: [SKIPPED]")

    # 2. Visuals
    if not skip_visuals:
        if dry_run:
            print("Step 2: [DRY RUN] Would generate visuals")
        else:
            from fantasyxii.stats.weekly_report import main as report
            from fantasyxii.viz.team_summary import main as summary
            from fantasyxii.viz.weekly_bars import main as bars

            _timed("Weekly recap", report, week=week)
            _timed("Team summary", summary, week=week)
            _timed("Category barplots", bars, week=week)
        done.append("Visuals")
    else:
        print("Step 2: [SKIPPED]")

    # 3. Predictions
    if not skip_predictions:
        if dry_run:
            print("Step 3: [DRY RUN] Would run predictions")
        else:
            from fantasyxii.stats.zscore import main as sim
            from fantasyxii.viz.predictions import main as viz_pred

            sim_week = (week + 1) if week is not None else None
            _timed("Z-score simulation", sim, week=sim_week)
            _timed("Prediction PNG", viz_pred, week=sim_week)
        done.append("Predictions")
    else:
        print("Step 3: [SKIPPED]")

    # 4. Web Export
    if not skip_export:
        if dry_run:
            print("Step 4: [DRY RUN] Would run Web Export")
        else:
            from fantasyxii.config import DAILY_STATS_DIR, PROJECT_ROOT
            from fantasyxii.pipeline.export_web import main as export_web

            # Write project web_data.json so the carousel (and MalliHub local) match Drive;
            # a stale local file would otherwise override rclone when building slides.
            _timed(
                "Web Export",
                export_web,
                str(PROJECT_ROOT),
                str(DAILY_STATS_DIR),
                also_upload=True,
            )
        done.append("Web Export")
    else:
        print("Step 4: [SKIPPED]")

    # 5. Matchup carousel (ordered images under outputs/matchup_{N}/)
    if carousel:
        if dry_run:
            print("Step 5: [DRY RUN] Would build matchup carousel images")
            done.append("Carousel")
        else:
            from fantasyxii.pipeline.carousel import infer_latest_completed_matchup_from_disk
            from fantasyxii.pipeline.carousel import main as carousel_main

            cm = week if week is not None else infer_latest_completed_matchup_from_disk()
            if cm is None:
                print("Step 5: [SKIPPED] Carousel — no --matchup and no weekly_team_stats on disk")
            else:
                _timed("Matchup carousel", carousel_main, cm)
            done.append("Carousel")

    print("\n=== Complete ===")
    for d in done:
        print(f"  - {d}")
    print()
