"""
FantasyXII – Matchup-period stats (on-disk filenames still use week_*)

Pulls box scores from ESPN for a matchup period and produces:
  - data/processed/weekly_team_stats/week_XX_team_stats.csv
  - data/processed/weekly_summaries/week_XX.csv
"""

import pandas as pd

from fantasyxii.config import (
    CATEGORY_DIRECTION,
    VALID_CATEGORIES,
    WEEKLY_STATS_DIR,
    WEEKLY_SUMMARY_DIR,
    setup_logging,
)
from fantasyxii.espn_client import connect_to_league
from fantasyxii.helpers.dates import infer_next_week

log = setup_logging("weekly")


def _team_stats(box_scores, week: int) -> pd.DataFrame:
    path = WEEKLY_STATS_DIR / f"week_{week:02}_team_stats.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        log.info("Exists: %s — skipping", path)
        return pd.read_csv(path)

    rows: list[dict] = []
    for m in box_scores:
        for team, stats in ((m.home_team, m.home_stats), (m.away_team, m.away_stats)):
            row = {"Week": week, "Team": team.team_abbrev}
            for c in VALID_CATEGORIES:
                row[c] = stats.get(c, {}).get("value", None)
            rows.append(row)

    df = pd.DataFrame(rows)
    df.to_csv(path, index=False)
    log.info("Team stats -> %s", path)
    return df


def _matchup_summary(box_scores, week: int) -> pd.DataFrame:
    path = WEEKLY_SUMMARY_DIR / f"week_{week}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        log.info("Exists: %s — skipping", path)
        return pd.read_csv(path)

    results: list[dict] = []
    for m in box_scores:
        hw, aw, ties = [], [], []
        sv: dict = {}
        for c in VALID_CATEGORIES:
            hv = m.home_stats.get(c, {}).get("value")
            av = m.away_stats.get(c, {}).get("value")
            sv[f"{c}_HOME"], sv[f"{c}_AWAY"] = hv, av
            if hv is None or av is None:
                continue
            hb = CATEGORY_DIRECTION[c]
            if (hv > av if hb else hv < av):
                hw.append(c)
            elif (av > hv if hb else av < hv):
                aw.append(c)
            else:
                ties.append(c)

        results.append({
            "Week": week,
            "Home Team": m.home_team.team_abbrev,
            "Away Team": m.away_team.team_abbrev,
            "Score": f"{len(hw)}-{len(aw)}-{len(ties)}",
            "Result": "Home" if len(hw) > len(aw) else "Away" if len(aw) > len(hw) else "Tie",
            "Home Wins": ", ".join(hw), "Away Wins": ", ".join(aw),
            **sv,
        })

    df = pd.DataFrame(results)
    df.to_csv(path, index=False)
    log.info("Matchup summary -> %s", path)
    return df


def main(week: int | None = None) -> None:
    week = week or infer_next_week()
    log.info("Generating matchup period %d outputs", week)
    box = connect_to_league().box_scores(matchup_period=week)
    _team_stats(box, week)
    _matchup_summary(box, week)
    log.info("Matchup period outputs complete")
