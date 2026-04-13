import json
import math
import os
import subprocess
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta
from io import StringIO
from pathlib import Path

import pandas as pd

from fantasyxii.config import LEAGUE_NAME, setup_logging, VALID_CATEGORIES, CATEGORY_DIRECTION
from fantasyxii.espn_client import connect_to_league

log = setup_logging("export_web")

# Matchup calendar for aggregating daily_stats CSVs (must stay aligned with MalliHub matchupDates)
MATCHUP_ISO_BOUNDS: dict[int, tuple[str, str]] = {
    1: ("2026-03-25", "2026-04-05"),
    2: ("2026-04-06", "2026-04-12"),
    3: ("2026-04-13", "2026-04-19"),
    4: ("2026-04-20", "2026-04-26"),
    5: ("2026-04-27", "2026-05-03"),
    6: ("2026-05-04", "2026-05-10"),
    7: ("2026-05-11", "2026-05-17"),
    8: ("2026-05-18", "2026-05-24"),
    9: ("2026-05-25", "2026-05-31"),
    10: ("2026-06-01", "2026-06-07"),
    11: ("2026-06-08", "2026-06-14"),
    12: ("2026-06-15", "2026-06-21"),
    13: ("2026-06-22", "2026-06-28"),
    14: ("2026-06-29", "2026-07-05"),
    15: ("2026-07-06", "2026-07-19"),
    16: ("2026-07-20", "2026-07-26"),
    17: ("2026-07-27", "2026-08-02"),
    18: ("2026-08-03", "2026-08-09"),
    19: ("2026-08-10", "2026-08-16"),
    20: ("2026-08-17", "2026-08-23"),
    21: ("2026-08-24", "2026-08-30"),
}

BASE_REMOTE = "mallitalytics:FantasyXII/data/processed/daily_stats"

# Parallel rclone/local reads — sequential cat was ~300+ round trips (~minutes).
_DEFAULT_CSV_WORKERS = 16


def _build_top_performers(daily_stats_dir: str | None = None) -> dict:
    """
    Pre-aggregate top performers per matchup week from daily CSVs.
    Reads from local path if provided, otherwise pulls via rclone.
    """

    def date_range(start: str, end: str) -> list[str]:
        today = date.today().isoformat()
        cap = min(end, today)
        out: list[str] = []
        cur = date.fromisoformat(start)
        end_d = date.fromisoformat(cap)
        while cur <= end_d:
            out.append(cur.isoformat())
            cur += timedelta(days=1)
        return out

    def load_csv(month: str, filename: str) -> pd.DataFrame | None:
        if daily_stats_dir:
            fp = Path(daily_stats_dir) / month / filename
            if fp.exists():
                return pd.read_csv(fp)
            return None
        try:
            result = subprocess.run(
                ["rclone", "cat", f"{BASE_REMOTE}/{month}/{filename}"],
                capture_output=True,
                text=True,
                check=True,
                timeout=120,
            )
            return pd.read_csv(StringIO(result.stdout))
        except Exception:
            return None

    def load_csv_key(key: tuple[str, str]) -> tuple[tuple[str, str], pd.DataFrame | None]:
        month, filename = key
        return key, load_csv(month, filename)

    def get_top(df: pd.DataFrame, col: str, asc: bool = False, n: int = 5) -> list:
        if col not in df.columns or df.empty:
            return []
        filtered = df[
            df[col].notna()
            & df[col].apply(lambda x: not (isinstance(x, float) and math.isinf(x)))
        ]
        ranked = filtered.nsmallest(n, col) if asc else filtered.nlargest(n, col)
        return (
            ranked[["name", "team", col]].rename(columns={col: "value"}).to_dict("records")
        )

    # Plan: all ISO dates needed per week, then one parallel load pass for unique CSVs.
    week_dates: dict[int, list[str]] = {}
    all_keys: set[tuple[str, str]] = set()
    for week, (start, end) in MATCHUP_ISO_BOUNDS.items():
        dates = date_range(start, end)
        if not dates:
            continue
        week_dates[week] = dates
        for d in dates:
            month = d[:7]
            all_keys.add((month, f"batting_{d}.csv"))
            all_keys.add((month, f"pitching_{d}.csv"))

    csv_cache: dict[tuple[str, str], pd.DataFrame | None] = {}
    if all_keys:
        n_workers = int(os.environ.get("EXPORT_WEB_CSV_WORKERS", str(_DEFAULT_CSV_WORKERS)))
        n_workers = max(1, min(n_workers, 64))
        keys_list = sorted(all_keys)
        log.info(
            f"  Loading {len(keys_list)} unique daily CSVs (up to {n_workers} parallel workers)..."
        )
        with ThreadPoolExecutor(max_workers=n_workers) as pool:
            futures = [pool.submit(load_csv_key, k) for k in keys_list]
            for fut in as_completed(futures):
                key, df = fut.result()
                csv_cache[key] = df

    result: dict = {}

    for week, dates in week_dates.items():
        bat_frames: list[pd.DataFrame] = []
        pit_frames: list[pd.DataFrame] = []
        for d in dates:
            month = d[:7]
            bf = csv_cache.get((month, f"batting_{d}.csv"))
            pf = csv_cache.get((month, f"pitching_{d}.csv"))
            if bf is not None:
                bat_frames.append(bf)
            if pf is not None:
                pit_frames.append(pf)

        if not bat_frames and not pit_frames:
            continue

        if bat_frames:
            bat = pd.concat(bat_frames, ignore_index=True)
            bat["name"] = bat.get("player_name", bat.get("PlayerName", "Unknown"))
            bat["team"] = bat.get("fantasy_team_abbrev", bat.get("team", "FA"))
            grp = bat.groupby("name", as_index=False).agg(
                team=("team", "first"),
                AB=("AB", "sum"),
                H=("H", "sum"),
                HR=("HR", "sum"),
                R=("R", "sum"),
                TB=("TB", "sum"),
                RBI=("RBI", "sum"),
                SB=("SB", "sum"),
                BB=("BB", "sum"),
            )
            grp["OPS"] = (grp["H"] + grp["BB"]) / (grp["AB"] + grp["BB"]).replace(
                0, float("nan")
            ) + grp["TB"] / grp["AB"].replace(0, float("nan"))
            grp["OPS"] = grp["OPS"].round(3)
            batters_out = {
                "h": get_top(grp, "H"),
                "r": get_top(grp, "R"),
                "hr": get_top(grp, "HR"),
                "tb": get_top(grp, "TB"),
                "rbi": get_top(grp, "RBI"),
                "sb": get_top(grp, "SB"),
                "ops": get_top(grp[grp["AB"] > 0], "OPS"),
            }
        else:
            batters_out = {}

        if pit_frames:
            pit = pd.concat(pit_frames, ignore_index=True)
            pit["name"] = pit.get("player_name", pit.get("PlayerName", "Unknown"))
            pit["team"] = pit.get("fantasy_team_abbrev", pit.get("team", "FA"))
            grp = pit.groupby("name", as_index=False).agg(
                team=("team", "first"),
                K=("K", "sum"),
                QS=("QS", "sum"),
                W=("W", "sum"),
                SVHD=("SVHD", "sum"),
                IP=("IP", "sum"),
                ER=("ER", "sum"),
                H_allowed=("H", "sum"),
                BB=("BB", "sum"),
            )
            grp["ERA"] = ((grp["ER"] * 9) / grp["IP"].replace(0, float("nan"))).round(3)
            grp["WHIP"] = ((grp["H_allowed"] + grp["BB"]) / grp["IP"].replace(0, float("nan"))).round(
                3
            )
            grp["K9"] = ((grp["K"] * 9) / grp["IP"].replace(0, float("nan"))).round(3)
            qualified = grp[grp["IP"] >= 5]
            pitchers_out = {
                "k": get_top(grp, "K"),
                "qs": get_top(grp, "QS"),
                "w": get_top(grp, "W"),
                "svhd": get_top(grp, "SVHD"),
                "era": get_top(qualified, "ERA", asc=True),
                "whip": get_top(qualified, "WHIP", asc=True),
                "k9": get_top(qualified, "K9"),
            }
        else:
            pitchers_out = {}

        result[str(week)] = {"batters": batters_out, "pitchers": pitchers_out}
        log.info(
            f"  Week {week}: aggregated {len(bat_frames)} batting + {len(pit_frames)} pitching files"
        )

    return result


def _get_teams_and_standings(league):
    standings = []
    teams_dict = {}

    sorted_teams = sorted(league.teams, key=lambda t: t.standing)
    for t in sorted_teams:
        t_abbrev = t.team_abbrev
        standings.append(
            {
                "rank": t.standing,
                "team": t_abbrev,
                "wins": t.wins,
                "losses": t.losses,
                "ties": t.ties,
                "streak": "",
            }
        )

        teams_dict[t_abbrev] = {
            "name": t.team_name,
            "owner": t.owners[0]["firstName"] + " " + t.owners[0]["lastName"]
            if t.owners
            else "Unknown",
            "record": f"{t.wins}-{t.losses}-{t.ties}",
        }

    return standings, teams_dict


def _get_matchups(league):
    matchups_list = []
    total_weeks = getattr(league.settings, "reg_season_count", 21) if hasattr(league, "settings") else 21

    team_map = {t.team_id: t.team_abbrev for t in league.teams}
    current_week = league.currentMatchupPeriod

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
                        hid_key = getattr(r_m.home_team, "team_id", None)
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
                            cat_data[c] = {"home": "-", "away": round(av, 3)}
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

                matchups_list.append(
                    {
                        "week": w,
                        "home_team": home_abbrev,
                        "away_team": away_abbrev,
                        "score": score_str,
                        "result": result,
                        "categories": cat_data,
                    }
                )
        except Exception as e:
            log.warning(f"Error fetching week {w} schedule: {e}")

    return matchups_list


def main(
    out_dir: str | None = None,
    daily_stats_dir: str | None = None,
    *,
    also_upload: bool = False,
) -> None:
    log.info("Connecting to ESPN API for Web Export...")
    league = connect_to_league()

    week = league.currentMatchupPeriod
    log.info(f"Extracting Web data for week {week}...")

    standings, teams_dict = _get_teams_and_standings(league)
    matchups = _get_matchups(league)

    log.info("Pre-aggregating top performers from daily CSVs...")
    top_performers = _build_top_performers(daily_stats_dir=daily_stats_dir)

    payload = {
        "meta": {
            "week": week,
            "last_updated": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "league_name": LEAGUE_NAME,
        },
        "standings": standings,
        "matchups": matchups,
        "teams": teams_dict,
        "topPerformers": top_performers,
    }

    remote_path = "mallitalytics:FantasyXII/web_data.json"

    if out_dir:
        out_path = Path(out_dir) / "web_data.json"
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with open(out_path, "w") as f:
            json.dump(payload, f, indent=2)
        log.info(f"Exported to local path: {out_path}")
        if also_upload:
            log.info(f"Uploading to {remote_path} via rclone...")
            subprocess.run(["rclone", "copyto", str(out_path), remote_path], check=True)
            log.info("Upload complete.")
    else:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp) / "web_data.json"
            with open(tmp_path, "w") as f:
                json.dump(payload, f, indent=2)

            log.info(f"Uploading to {remote_path} via rclone...")
            subprocess.run(["rclone", "copyto", str(tmp_path), remote_path], check=True)
            log.info("Upload complete.")


if __name__ == "__main__":
    import sys

    out_dir = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("WEB_DATA_OUT_DIR")
    daily_stats_dir = sys.argv[2] if len(sys.argv) > 2 else os.environ.get("DAILY_STATS_DIR")
    main(out_dir=out_dir, daily_stats_dir=daily_stats_dir)
