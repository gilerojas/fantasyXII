"""
FantasyXII CLI

Usage:
    python -m fantasyxii monday  [--matchup N] [--dry-run] [--carousel] [--skip-stats] [--skip-visuals] [--skip-predictions] [--skip-export]
    python -m fantasyxii carousel [--matchup N] [--out DIR] [--skip-mvp] [--no-sync-daily-stats]
    python -m fantasyxii weekly  [--matchup N]
    python -m fantasyxii daily   schedule-freeze | freeze-rosters | extract-stats [--date YYYY-MM-DD] [--roster-date YYYY-MM-DD] [--warehouse-dir PATH]
    python -m fantasyxii highlights [--date YYYY-MM-DD]
    python -m fantasyxii league-docs [--out DIR]
    python -m fantasyxii spring-training [--pitches-dir DIR] [--out DIR] [--min-pa N] [--min-bf N] [--open]
    python -m fantasyxii supabase-sync [--all | --date YYYY-MM-DD] [--env-file PATH] [--service-role-key-file PATH] [--dry-run] ...
"""

import argparse
import sys


def _monday(args):
    from fantasyxii.pipeline.monday import run
    run(
        week=args.week,
        skip_stats=args.skip_stats,
        skip_visuals=args.skip_visuals,
        skip_predictions=args.skip_predictions,
        skip_export=args.skip_export,
        dry_run=args.dry_run,
        carousel=getattr(args, "carousel", False),
    )


def _weekly(args):
    from fantasyxii.pipeline.weekly import main
    main(week=args.week)


def _daily(args):
    from fantasyxii.pipeline.daily import schedule_freeze, freeze_rosters, extract_stats
    if getattr(args, "date", None) and args.stage != "extract-stats":
        print("--date only applies to extract-stats", file=sys.stderr)
        sys.exit(1)
    if args.stage == "extract-stats":
        extract_stats(
            stats_date=args.date,
            roster_date=getattr(args, "roster_date", None),
            warehouse_dir=getattr(args, "warehouse_dir", None),
        )
        return
    dispatch = {
        "schedule-freeze": schedule_freeze,
        "freeze-rosters": freeze_rosters,
    }
    fn = dispatch.get(args.stage)
    if fn is None:
        print(f"Unknown daily stage: {args.stage}")
        print(f"Choose from: schedule-freeze, freeze-rosters, extract-stats")
        sys.exit(1)
    fn()


def _highlights(args):
    from fantasyxii.stats.highlights import main
    main(stats_date=args.date, roster_date=getattr(args, "roster_date", None))


def _league_docs(args):
    from fantasyxii.pipeline.export_league_docs import main as export_docs
    export_docs(out_dir=args.out)


def _export_web(args):
    from fantasyxii.pipeline.export_web import main as export_web
    export_web(out_dir=args.out)


def _carousel(args):
    from pathlib import Path

    from fantasyxii.pipeline.carousel import main as carousel_main

    carousel_main(
        args.matchup,
        out_dir=Path(args.out).expanduser() if args.out else None,
        skip_mvp=args.skip_mvp,
        sync_daily_stats=not args.no_sync_daily_stats,
        export_web_first=getattr(args, "export_web_first", False),
    )


def _supabase_sync(args):
    from fantasyxii.pipeline.supabase_sync import main_cli

    main_cli(args)


def _spring_training(args):
    from pathlib import Path

    from fantasyxii.viz.spring_training_report import main as st_main

    st_main(
        pitches_dir=args.pitches_dir,
        out_dir=Path(args.out) if args.out else None,
        min_pa=args.min_pa,
        min_bf=args.min_bf,
        open_browser=getattr(args, "open", False),
        write_html=getattr(args, "html", False),
        legacy_table_pngs=getattr(args, "legacy_pngs", False),
    )


def main():
    parser = argparse.ArgumentParser(prog="fantasyxii", description="FantasyXII CLI")
    sub = parser.add_subparsers(dest="command")

    # monday
    p_mon = sub.add_parser("monday", help="Run the full Monday workflow (per ESPN matchup period)")
    p_mon.add_argument(
        "--matchup",
        "--week",
        type=int,
        dest="week",
        metavar="N",
        help="ESPN matchup period (1-based). Alias: --week. Periods may span multiple calendar weeks.",
    )
    p_mon.add_argument("--dry-run", action="store_true")
    p_mon.add_argument("--skip-stats", action="store_true")
    p_mon.add_argument("--skip-visuals", action="store_true")
    p_mon.add_argument("--skip-predictions", action="store_true")
    p_mon.add_argument(
        "--skip-export",
        action="store_true",
        help="Skip MalliHub / web export (export-web)",
    )
    p_mon.add_argument(
        "--carousel",
        action="store_true",
        help="After workflow, build outputs/matchup_{N}/ carousel (uses --matchup or latest week on disk)",
    )
    p_mon.set_defaults(func=_monday)

    # weekly
    p_wk = sub.add_parser(
        "weekly",
        help="Generate team stats and matchup summaries for one ESPN matchup period",
    )
    p_wk.add_argument(
        "--matchup",
        "--week",
        type=int,
        dest="week",
        metavar="N",
        help="ESPN matchup period (1-based). Alias: --week.",
    )
    p_wk.set_defaults(func=_weekly)

    # daily
    p_dy = sub.add_parser("daily", help="Run a daily pipeline stage")
    p_dy.add_argument("stage", choices=["schedule-freeze", "freeze-rosters", "extract-stats"])
    p_dy.add_argument(
        "--date",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Slate date for extract-stats only (default: freeze_time.json date)",
    )
    p_dy.add_argument(
        "--roster-date",
        dest="roster_date",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Use a different date's roster for fantasy ownership (backfill use-case)",
    )
    p_dy.add_argument(
        "--warehouse-dir",
        dest="warehouse_dir",
        type=str,
        default=None,
        metavar="PATH",
        help="Directory of local game_*_YYYYMMDD_feed_live.json.gz files (skips Stats API)",
    )
    p_dy.set_defaults(func=_daily)

    # highlights
    p_hl = sub.add_parser("highlights", help="Generate daily top-performer highlights")
    p_hl.add_argument(
        "--date",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Slate date (default: freeze_time.json date)",
    )
    p_hl.add_argument(
        "--roster-date",
        dest="roster_date",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Roster date for ownership lookup when stats lack embedded fantasy columns",
    )
    p_hl.set_defaults(func=_highlights)

    # league-docs
    p_ld = sub.add_parser(
        "league-docs",
        help="Export teams, rosters & draft to .docs/ (requires .env)",
    )
    p_ld.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output directory (default: project .docs/)",
    )
    p_ld.set_defaults(func=_league_docs)
    
    # export-web
    p_ew = sub.add_parser(
        "export-web",
        help="Export data for MalliHub to Google Drive (or local override)",
    )
    p_ew.add_argument(
        "--out",
        type=str,
        default=None,
        help="Local output directory. If unset, pushes to Google Drive mallitalytics:FantasyXII/ instead.",
    )
    p_ew.set_defaults(func=_export_web)

    # carousel — ordered matchup images under outputs/matchup_{N}/
    p_car = sub.add_parser(
        "carousel",
        help="Build matchup carousel PNGs (results, standings, Monday visuals, MVP)",
    )
    p_car.add_argument(
        "--matchup",
        "--week",
        type=int,
        dest="matchup",
        metavar="N",
        default=None,
        help="ESPN matchup period. If omitted, uses latest week_*_team_stats.csv on disk.",
    )
    p_car.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output directory (default: outputs/matchup_{N}/)",
    )
    p_car.add_argument(
        "--skip-mvp",
        action="store_true",
        help="Skip daily-stats MVP slide (placeholder only)",
    )
    p_car.add_argument(
        "--no-sync-daily-stats",
        action="store_true",
        help="Skip rclone sync of daily_stats into data/processed/daily_stats/ (use when already synced)",
    )
    p_car.add_argument(
        "--export-web-first",
        action="store_true",
        help="Refresh web_data.json from ESPN (writes project web_data.json) before results/standings slides",
    )
    p_car.set_defaults(func=_carousel)

    # spring-training (Mallitalytics MLB warehouse Parquet)
    p_st = sub.add_parser(
        "spring-training",
        help="Spring training summary from Mallitalytics warehouse (set MLB_WAREHOUSE_ROOT in .env)",
    )
    p_st.add_argument(
        "--pitches-dir",
        type=str,
        default=None,
        help="Override path to pitches_enriched/ (default: env MLB_SPRING_TRAINING_PITCHES_DIR or MLB_WAREHOUSE_ROOT)",
    )
    p_st.add_argument(
        "--out",
        type=str,
        default=None,
        help="Output directory for PNGs (default: outputs/spring_training/)",
    )
    p_st.add_argument("--min-pa", type=int, default=15, help="Min PA for batter leaderboard")
    p_st.add_argument("--min-bf", type=int, default=20, help="Min BF for pitcher leaderboard")
    p_st.add_argument(
        "--open",
        action="store_true",
        help="Open the roster PDF (or team chart PNG) after generating",
    )
    p_st.add_argument(
        "--html",
        action="store_true",
        help="Also write .docs/spring_training_report.html",
    )
    p_st.add_argument(
        "--legacy-pngs",
        action="store_true",
        help="Also export league-wide PNG tables (dataframe_image)",
    )
    p_st.set_defaults(func=_spring_training)

    # supabase-sync — local Drive -> Supabase mirror (does not change Drive workflows)
    p_sb = sub.add_parser(
        "supabase-sync",
        help="Sync daily_stats + rosters + web_data.json from Google Drive into Supabase (local only)",
    )
    p_sb.add_argument(
        "--all",
        action="store_true",
        help="Discover all roster/stat dates via rclone lsf on the Drive remotes and upsert each",
    )
    p_sb.add_argument(
        "--date",
        type=str,
        default=None,
        metavar="YYYY-MM-DD",
        help="Sync a single slate date (batting, pitching, rosters if present on Drive)",
    )
    p_sb.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse and validate CSVs but do not write to Supabase",
    )
    p_sb.add_argument(
        "--no-validate",
        action="store_true",
        help="Skip weekly matchup validation against web_data.json",
    )
    p_sb.add_argument(
        "--validate-all-weeks",
        action="store_true",
        help="Validate every matchup week 1–21 (slow); default validates only meta.week from web_data.json",
    )
    p_sb.add_argument(
        "--reports-dir",
        type=str,
        default=None,
        help="Where to write sync_report_*.json/.md (default: ./validation_reports)",
    )
    p_sb.add_argument(
        "--stats-remote",
        type=str,
        default=None,
        help="Override rclone remote base for daily_stats (default env FANTASYXII_DAILY_STATS_REMOTE_BASE)",
    )
    p_sb.add_argument(
        "--rosters-remote",
        type=str,
        default=None,
        help="Override rclone remote base for rosters (default env FANTASYXII_ROSTERS_REMOTE_BASE)",
    )
    p_sb.add_argument(
        "--web-remote",
        type=str,
        default=None,
        help="Override rclone path for web_data.json (default env FANTASYXII_WEB_DATA_REMOTE)",
    )
    p_sb.add_argument(
        "--workers",
        type=int,
        default=8,
        help="Parallel dates for --all (default 8)",
    )
    p_sb.add_argument(
        "--env-file",
        type=str,
        default=None,
        metavar="PATH",
        help="Load Supabase (and other) vars from this .env file after .env/.env.local "
        "(e.g. path to MalliHub/.env.local)",
    )
    p_sb.add_argument(
        "--service-role-key-file",
        type=str,
        default=None,
        metavar="PATH",
        help="File whose first line is the Supabase service_role JWT (use if you keep it out of .env.local)",
    )
    p_sb.set_defaults(func=_supabase_sync)

    args = parser.parse_args()
    if not args.command:
        parser.print_help()
        sys.exit(0)
    args.func(args)


if __name__ == "__main__":
    main()
