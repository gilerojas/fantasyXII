import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from fantasyxii.config import LEAGUE_NAME, setup_logging, VALID_CATEGORIES, CATEGORY_DIRECTION
from fantasyxii.espn_client import connect_to_league

log = setup_logging("export_web")


def _get_teams_and_standings(league):
    standings = []
    teams_dict = {}
    
    sorted_teams = sorted(league.teams, key=lambda t: t.standing)
    for t in sorted_teams:
        t_abbrev = t.team_abbrev
        standings.append({
            "rank": t.standing,
            "team": t_abbrev,
            "wins": t.wins,
            "losses": t.losses,
            "ties": t.ties,
            "streak": ""
        })
        
        teams_dict[t_abbrev] = {
            "name": t.team_name,
            "owner": t.owners[0]["firstName"] + " " + t.owners[0]["lastName"] if t.owners else "Unknown",
            "record": f"{t.wins}-{t.losses}-{t.ties}",
        }
        
    return standings, teams_dict


def _get_matchups(league):
    matchups_list = []
    total_weeks = getattr(league.settings, 'reg_season_count', 21) if hasattr(league, 'settings') else 21
    
    team_map = {t.team_id: t.team_abbrev for t in league.teams}
    current_week = league.currentMatchupPeriod
    
    import math

    for w in range(1, total_weeks + 1):
        try:
            d = league.espn_request.league_get(params={"view": "mMatchup", "mMatchupPeriodId": w})
            schedule = d.get("schedule", [])
            period_matches = [m for m in schedule if m.get("matchupPeriodId") == w]
            
            # Pre-fetch box scores for past/current weeks
            box_by_home_id = {}
            if w <= current_week:
                try:
                    real_box = league.box_scores(matchup_period=w)
                    for r_m in real_box:
                        hid_key = getattr(r_m.home_team, 'team_id', None)
                        if hid_key:
                            box_by_home_id[hid_key] = r_m
                except Exception as e:
                    log.warning(f"Could not fetch box scores for week {w}: {e}")
            
            for m in period_matches:
                vid = m.get("away", {}).get("teamId")
                hid = m.get("home", {}).get("teamId")
                if not vid or not hid:
                    continue
                
                away_abbrev = team_map.get(vid, str(vid))
                home_abbrev = team_map.get(hid, str(hid))
                
                cat_data = {c: {"home": "-", "away": "-"} for c in VALID_CATEGORIES}
                score_str = "0-0-0"
                result = "TBD"
                
                if w <= current_week and hid in box_by_home_id:
                    r_m = box_by_home_id[hid]
                    hw, aw, ties = 0, 0, 0
                    for c in VALID_CATEGORIES:
                        if c not in r_m.home_stats or c not in r_m.away_stats:
                            continue
                        hv = r_m.home_stats[c].get("value")
                        av = r_m.away_stats[c].get("value")
                        if hv is None or av is None:
                            continue
                        
                        # Guard against inf/nan (ERA/WHIP with 0 IP) and non-numeric strings
                        try:
                            hv = float(hv)
                            av = float(av)
                        except (TypeError, ValueError):
                            cat_data[c] = {"home": "-", "away": "-"}
                            ties += 1
                            continue
                        
                        h_inf = math.isinf(hv) or math.isnan(hv)
                        a_inf = math.isinf(av) or math.isnan(av)
                        
                        if h_inf and a_inf:
                            cat_data[c] = {"home": "-", "away": "-"}
                            ties += 1
                            continue
                        elif h_inf:
                            cat_data[c] = {"home": "∞", "away": round(av, 3)}
                            aw += 1  # inf ERA/WHIP = bad = loses
                            continue
                        elif a_inf:
                            cat_data[c] = {"home": round(hv, 3), "away": "∞"}
                            hw += 1
                            continue
                        
                        cat_data[c] = {"home": round(hv, 3), "away": round(av, 3)}
                        lower_is_better = not CATEGORY_DIRECTION.get(c, True)
                        if hv == av:
                            ties += 1
                        elif (hv > av and not lower_is_better) or (hv < av and lower_is_better):
                            hw += 1
                        else:
                            aw += 1
                    
                    result = "Home" if hw > aw else "Away" if aw > hw else "Tie"
                    score_str = f"{hw}-{aw}-{ties}"
                elif w > current_week:
                    result = "TBD"
                    score_str = "TBD"
                            
                matchups_list.append({
                    "week": w,
                    "home_team": home_abbrev,
                    "away_team": away_abbrev,
                    "score": score_str,
                    "result": result,
                    "categories": cat_data
                })
        except Exception as e:
            log.warning(f"Error fetching week {w} schedule: {e}")
            
    return matchups_list


def main(out_dir: str | None = None) -> None:
    log.info("Connecting to ESPN API for Web Export...")
    league = connect_to_league()
    
    week = league.currentMatchupPeriod
    log.info(f"Extracting Web data for week {week}...")
    
    standings, teams_dict = _get_teams_and_standings(league)
    matchups = _get_matchups(league)
    
    payload = {
        "meta": {
            "week": week,
            "last_updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "league_name": LEAGUE_NAME
        },
        "standings": standings,
        "matchups": matchups,
        "teams": teams_dict
    }
    
    if out_dir:
        out_path = Path(out_dir) / "web_data.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            json.dump(payload, f, indent=2)
        log.info(f"Exported to local path: {out_path}")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp) / "web_data.json"
            with open(tmp_path, "w") as f:
                json.dump(payload, f, indent=2)
            
            remote_path = "mallitalytics:FantasyXII/web_data.json"
            log.info(f"Uploading to {remote_path} via rclone...")
            subprocess.run(["rclone", "copyto", str(tmp_path), remote_path], check=True)
            log.info("Upload complete.")

if __name__ == "__main__":
    main()
