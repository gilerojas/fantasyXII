import os
import re

from espn_api.baseball import League
from espn_api.requests.espn_requests import ESPNUnknownError

from fantasyxii.config import LEAGUE_YEAR, PROJECT_ROOT


def _strip_env(val: str | None) -> str | None:
    if val is None:
        return None
    s = val.strip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in "\"'":
        s = s[1:-1]
    return s


def connect_to_league() -> League:
    """Connect to the ESPN Fantasy Baseball league for the configured season."""
    raw_id = _strip_env(os.getenv("ESPN_LEAGUE_ID"))
    if not raw_id:
        raise ValueError(
            "ESPN_LEAGUE_ID is missing or empty. Add it to "
            f"{PROJECT_ROOT / '.env'} (copy from .env.example). "
            "If you run scripts from the IDE, the project-root .env is still loaded automatically."
        )
    if not re.fullmatch(r"\d+", raw_id):
        raise ValueError(
            f"ESPN_LEAGUE_ID must be digits only (got {raw_id!r}). "
            "Use the number from your league URL: fantasy.espn.com/baseball/league/<ID>/..."
        )

    year = int(os.getenv("LEAGUE_YEAR", LEAGUE_YEAR))
    espn_s2 = _strip_env(os.getenv("ESPN_S2"))
    swid = _strip_env(os.getenv("ESPN_SWID"))

    try:
        # Use fetch_league=False so we can skip _fetch_players(), which downloads
        # every MLB player from ESPN and can hang on slow connections. The player
        # map is not needed for box_scores() or team-level stat extraction.
        lg = League(
            league_id=int(raw_id),
            year=year,
            espn_s2=espn_s2,
            swid=swid,
            fetch_league=False,
        )
        lg._fetch_players = lambda: None  # skip the massive all-players endpoint
        lg.fetch_league()
        if lg._box_score_class is None:
            lg._box_score_class = lg._set_scoring_class(lg.scoring_type)
        return lg
    except ESPNUnknownError as e:
        msg = (
            f"ESPN API error while opening league {raw_id} (year={year}): {e}\n"
            "Checklist:\n"
            f"  • .env loaded from: {PROJECT_ROOT / '.env'}\n"
            "  • LEAGUE_YEAR matches ESPN’s season for that league (if 2026 fails, try 2025).\n"
            "  • ESPN_S2 and ESPN_SWID are fresh from browser cookies (they expire).\n"
            "  • Private leagues need both cookies; public leagues may work without them.\n"
            "Run from project folder: `fantasyxii league-docs` (venv activated)."
        )
        raise RuntimeError(msg) from e
