import json
import re
from pathlib import Path

from fantasyxii.config import WEEKLY_STATS_DIR, FREEZE_TIME_FILE


def infer_next_week(stats_dir: str | Path | None = None) -> int:
    """
    Infer the next unprocessed fantasy week by scanning existing team stats.
    Falls back to ESPN API if no local files exist yet.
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
    return connect_to_league().current_matchup_period - 1


def load_freeze_date() -> str:
    """Load the freeze date (YYYY-MM-DD) from freeze_time.json."""
    with open(FREEZE_TIME_FILE) as f:
        return json.load(f)["date"]
