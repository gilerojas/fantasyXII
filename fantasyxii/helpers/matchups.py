from fantasyxii.espn_client import connect_to_league


def get_week_matchups(week_num: int) -> list[tuple[str, str]]:
    """
    Fetch matchups for a given week from the ESPN API.
    Returns a list of (home_abbrev, away_abbrev) tuples.
    """
    box_scores = connect_to_league().box_scores(matchup_period=week_num)
    return [
        (m.home_team.team_abbrev, m.away_team.team_abbrev)
        for m in box_scores
    ]
