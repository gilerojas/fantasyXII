"""
FantasyXII – Daily Top Performers

Identifies the top-5 batters and pitchers from daily box-score data, merges
fantasy-team ownership, and exports a branded PNG.

Input:   data/processed/daily_stats + daily_rosters
Output:  outputs/highlight_tables/top_performers_<date>.png
"""

import json

import pandas as pd

from fantasyxii.config import (
    DAILY_ROSTERS_DIR,
    DAILY_STATS_DIR,
    HIGHLIGHT_TABLES_DIR,
    MLB_ID_CACHE_FILE,
    setup_logging,
)
from fantasyxii.helpers.dates import load_freeze_date
from fantasyxii.viz.branding import export_highlight_tables_as_image

log = setup_logging("highlights")


def _merge_ownership(df: pd.DataFrame, rosters: pd.DataFrame, id_map: dict) -> pd.DataFrame:
    df = df.copy()
    df["mlb_id"] = df["mlb_id"].astype(str)
    # extract_stats already joins fantasy team onto batting/pitching CSVs
    if "fantasy_team_abbrev" in df.columns:
        df["team_abbrev"] = df["fantasy_team_abbrev"]
        return df
    rosters = rosters.copy()
    rosters["cache_key"] = rosters["player_name"] + "|" + rosters["pro_team"]
    rosters["mlb_id"] = rosters["cache_key"].map(id_map)
    rosters.dropna(subset=["mlb_id"], inplace=True)
    rosters["mlb_id"] = rosters["mlb_id"].astype(int).astype(str)
    return df.merge(rosters[["mlb_id", "team_abbrev"]], on="mlb_id", how="left")


def _gsc(row: pd.Series) -> float:
    ip_full = int(row["IP"])
    ip_frac = row["IP"] - ip_full
    outs = ip_full * 3 + round(ip_frac * 10 * 3 / 3)
    return round(40 + 2 * outs + row["K"] - 2 * row["BB"] - 2 * row["H"] - 3 * row["ER"] - 6 * row["HR"], 1)


def _top_pitchers(df: pd.DataFrame, n: int = 5) -> pd.DataFrame:
    df = df.copy()
    df["GSc"] = df.apply(_gsc, axis=1)
    df["K/BB"] = df["K"] / df["BB"].replace(0, 1)
    return (
        df.sort_values("GSc", ascending=False)
        [["player_name", "team_abbrev", "GSc", "IP", "H", "ER", "BB", "K", "HR", "QS", "ERA", "WHIP", "K/BB"]]
        .head(n)
    )


def _top_batters(df: pd.DataFrame, n: int = 5, min_pa: int = 4) -> pd.DataFrame:
    df = df.copy()
    df["PA"] = df["AB"] + df["BB"]
    q = df[df["PA"] >= min_pa].copy()
    q["wOPS"] = q["OPS"] * (q["PA"] / q["PA"].max())
    q["H/AB"] = q["H"].astype(str) + "/" + q["AB"].astype(str)
    return (
        q.sort_values("wOPS", ascending=False)
        [["player_name", "team_abbrev", "H/AB", "R", "HR", "TB", "RBI", "BB", "SB", "OPS"]]
        .head(n)
    )


def _fmt_ip(ip: float) -> str:
    outs = round(ip * 3)
    return f"{outs // 3}.{outs % 3}"


def main(*, stats_date: str | None = None, roster_date: str | None = None) -> None:
    date = stats_date if stats_date is not None else load_freeze_date()
    r_date = roster_date if roster_date is not None else date
    month = date[:7]
    r_month = r_date[:7]
    log.info("Generating highlights for %s (roster: %s)", date, r_date)

    try:
        bat = pd.read_csv(DAILY_STATS_DIR / month / f"batting_{date}.csv")
        pit = pd.read_csv(DAILY_STATS_DIR / month / f"pitching_{date}.csv")
    except FileNotFoundError as e:
        log.warning("Missing stats input — skipping: %s", e)
        return

    # Roster + id_map needed only when stats CSVs lack embedded fantasy columns
    stats_have_fantasy = "fantasy_team_abbrev" in bat.columns
    rost = pd.DataFrame()
    id_map: dict = {}
    if not stats_have_fantasy:
        roster_path = DAILY_ROSTERS_DIR / r_month / f"rosters_{r_date}.csv"
        if not roster_path.exists():
            log.warning("Roster not found for %s and stats lack fantasy columns — skipping: %s", r_date, roster_path)
            return
        try:
            rost = pd.read_csv(roster_path)
            with open(MLB_ID_CACHE_FILE) as f:
                id_map = json.load(f)
        except FileNotFoundError as e:
            log.warning("Missing roster/cache input — skipping: %s", e)
            return

    bat = _merge_ownership(bat, rost, id_map)
    pit = _merge_ownership(pit, rost, id_map)

    tb = _top_batters(bat)
    tp = _top_pitchers(pit)

    tb["OPS"] = tb["OPS"].round(3)
    tp["IP"] = tp["IP"].apply(_fmt_ip)
    tp[["ERA", "WHIP", "K/BB"]] = tp[["ERA", "WHIP", "K/BB"]].round(2)
    tp["GSc"] = tp["GSc"].round(0).astype(int)

    HIGHLIGHT_TABLES_DIR.mkdir(parents=True, exist_ok=True)
    out = HIGHLIGHT_TABLES_DIR / f"top_performers_{date}.png"
    export_highlight_tables_as_image(tb, tp, date, out)
    log.info("Highlight image -> %s", out)
