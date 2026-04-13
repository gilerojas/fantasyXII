import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from fantasyxii.config import WEEKLY_STATS_DIR, FREEZE_TIME_FILE

_SD_TZ = ZoneInfo("America/Santo_Domingo")


def infer_next_week(stats_dir: str | Path | None = None) -> int:
    """
    Infer the next unprocessed ESPN matchup period by scanning existing team stats
    files (still named week_* on disk). Falls back to ESPN if no local files exist.
    """
    stats_dir = Path(stats_dir) if stats_dir else WEEKLY_STATS_DIR
    week_numbers: list[int] = []

    if stats_dir.exists():
        for f in stats_dir.glob("week_*_team_stats.csv"):
            match = re.search(r"week_(\d+)_team_stats\.csv", f.name)
            if match:
                week_numbers.append(int(match.group(1)))

    if week_numbers:
        return max(week_numbers) + 1

    from fantasyxii.espn_client import connect_to_league

    league = connect_to_league()
    return league.currentMatchupPeriod - 1


def load_freeze_date() -> str:
    """Load the freeze date (YYYY-MM-DD) from freeze_time.json."""
    with open(FREEZE_TIME_FILE) as f:
        return json.load(f)["date"]


def yesterday_slate_date() -> str:
    """
    Previous calendar day in America/Santo_Domingo (YYYY-MM-DD).

    Used when extract + highlights run the morning *after* the slate: ``freeze_time.json``
    may already describe today's slate, but stats and PNGs must target yesterday's rosters.
    """
    return (datetime.now(_SD_TZ).date() - timedelta(days=1)).isoformat()
