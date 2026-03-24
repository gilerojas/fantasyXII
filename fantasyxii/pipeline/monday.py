"""
FantasyXII – Monday Workflow Orchestrator

Runs the full weekly pipeline with a single command. Includes per-step
wall-clock timing and a --dry-run flag.

Usage: python -m fantasyxii monday [--week N] [--dry-run] [--skip-*]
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
    dry_run: bool = False,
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

    print("\n=== Complete ===")
    for d in done:
        print(f"  - {d}")
    print()
