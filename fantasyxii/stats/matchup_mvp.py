"""
League-wide matchup-period MVP from aggregated daily batting/pitching rows.

Uses z-score style weights over H2H-relevant counting stats; picks one winner
between batter and pitcher pools via normalized scores.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from fantasyxii.config import setup_logging

log = setup_logging("matchup_mvp")

# Minimum activity in the matchup window (slightly relaxed for short slates)
MIN_BATTER_PA = 12
MIN_PITCHER_IP_OUTS = 12  # ~4 IP

# Batter stats: higher is better (aligned with league categories)
BATTER_Z_COLS = ["H", "R", "HR", "TB", "RBI", "SB", "OPS"]
BATTER_WEIGHTS: dict[str, float] = {
    "H": 1.0,
    "R": 1.0,
    "HR": 1.2,
    "TB": 1.0,
    "RBI": 1.0,
    "SB": 1.1,
    "OPS": 1.2,
}

# Pitcher: lower is better for ERA, WHIP
PITCHER_Z_COLS_HIGH = ["K", "QS", "W", "K/9", "SVHD"]
PITCHER_Z_COLS_LOW = ["ERA", "WHIP"]
PITCHER_WEIGHTS: dict[str, float] = {
    "K": 1.0,
    "QS": 1.3,
    "W": 1.2,
    "K/9": 1.0,
    "SVHD": 1.1,
    "ERA": 1.2,
    "WHIP": 1.2,
}


def _ip_string_to_outs(ip_s: str | float) -> float:
    if pd.isna(ip_s):
        return 0.0
    s = str(ip_s).strip()
    try:
        if "." in s:
            whole, frac = s.split(".", 1)
            w = int(whole) if whole else 0
            f = int(frac[0]) if frac else 0
            return w * 3 + min(f, 2)
        return float(s) * 3
    except (ValueError, TypeError):
        return 0.0


def aggregate_batters(bat: pd.DataFrame) -> pd.DataFrame:
    if bat.empty or "mlb_id" not in bat.columns:
        return pd.DataFrame()
    b = bat.copy()
    b["mlb_id"] = b["mlb_id"].astype(str)
    g = b.groupby("mlb_id", as_index=False)
    sums = g[["AB", "BB", "H", "R", "HR", "TB", "RBI", "SB"]].sum()
    first_cols = ["player_name", "fantasy_team_abbrev", "team"]
    avail = [c for c in first_cols if c in b.columns]
    if avail:
        meta = g[avail].first()
        grouped = sums.merge(meta, on="mlb_id", how="left")
    else:
        grouped = sums
    grouped["PA"] = grouped["AB"] + grouped["BB"]
    grouped["OBP"] = np.where(
        grouped["PA"] > 0,
        (grouped["H"] + grouped["BB"]) / grouped["PA"],
        0.0,
    )
    grouped["SLG"] = np.where(
        grouped["AB"] > 0,
        grouped["TB"] / grouped["AB"],
        0.0,
    )
    grouped["OPS"] = grouped["OBP"] + grouped["SLG"]
    return grouped


def aggregate_pitchers(pit: pd.DataFrame) -> pd.DataFrame:
    if pit.empty or "mlb_id" not in pit.columns:
        return pd.DataFrame()
    pit = pit.copy()
    pit["mlb_id"] = pit["mlb_id"].astype(str)
    rows: list[dict] = []
    for pid, g in pit.groupby("mlb_id"):
        outs = sum(_ip_string_to_outs(x) for x in g["IP"])
        ip = outs / 3.0
        er = g["ER"].sum()
        h = g["H"].sum()
        bb = g["BB"].sum()
        k = g["K"].sum()
        qs = g["QS"].sum()
        w = g["W"].sum()
        svhd = g["SVHD"].sum()
        era = (er * 9 / ip) if ip > 0 else np.nan
        whip = ((h + bb) / ip) if ip > 0 else np.nan
        k9 = (k * 9 / ip) if ip > 0 else 0.0
        name = g["player_name"].dropna().iloc[0] if g["player_name"].notna().any() else ""
        fta = (
            g["fantasy_team_abbrev"].dropna().iloc[0]
            if "fantasy_team_abbrev" in g.columns and g["fantasy_team_abbrev"].notna().any()
            else ""
        )
        team = g["team"].dropna().iloc[0] if g["team"].notna().any() else ""
        rows.append({
            "mlb_id": pid,
            "player_name": name,
            "fantasy_team_abbrev": fta,
            "team": team,
            "IP_outs": outs,
            "IP": ip,
            "ER": er,
            "K": k,
            "QS": qs,
            "W": w,
            "SVHD": svhd,
            "ERA": era,
            "WHIP": whip,
            "K/9": k9,
        })
    return pd.DataFrame(rows)


def _zscore(series: pd.Series) -> pd.Series:
    s = series.astype(float)
    mu = s.mean()
    sd = s.std()
    if sd == 0 or np.isnan(sd):
        return pd.Series(0.0, index=s.index)
    return (s - mu) / sd


def score_batters(df: pd.DataFrame) -> pd.DataFrame:
    q = df[df["PA"] >= MIN_BATTER_PA].copy()
    if q.empty:
        return q
    q["PerformanceScore"] = 0.0
    for col in BATTER_Z_COLS:
        if col not in q.columns:
            continue
        z = _zscore(q[col])
        q["PerformanceScore"] += z * BATTER_WEIGHTS.get(col, 1.0)
    return q


def score_pitchers(df: pd.DataFrame) -> pd.DataFrame:
    q = df[df["IP_outs"] >= MIN_PITCHER_IP_OUTS].copy()
    if q.empty:
        return q
    q["PerformanceScore"] = 0.0
    for col in PITCHER_Z_COLS_HIGH:
        if col not in q.columns:
            continue
        z = _zscore(q[col].fillna(0))
        q["PerformanceScore"] += z * PITCHER_WEIGHTS.get(col, 1.0)
    for col in PITCHER_Z_COLS_LOW:
        if col not in q.columns:
            continue
        z = _zscore(q[col].fillna(q[col].median()))
        q["PerformanceScore"] -= z * PITCHER_WEIGHTS.get(col, 1.0)
    return q


def pick_matchup_mvp(
    bat_df: pd.DataFrame,
    pit_df: pd.DataFrame,
) -> dict | None:
    """Legacy single MVP (combined). Prefer pick_matchup_mvp_top3 for carousel."""
    top_b, top_p = pick_matchup_mvp_top3(bat_df, pit_df)
    if top_b:
        return top_b[0]
    if top_p:
        return top_p[0]
    return None


def _row_from_batter_series(b: pd.Series, rank: int) -> dict:
    return {
        "rank": rank,
        "role": "batter",
        "mlb_id": str(int(float(b["mlb_id"]))) if pd.notna(b["mlb_id"]) else str(b["mlb_id"]),
        "player_name": str(b.get("player_name", "")),
        "fantasy_team_abbrev": str(b.get("fantasy_team_abbrev", "") or ""),
        "team": str(b.get("team", "") or ""),
        "PerformanceScore": float(b["PerformanceScore"]),
        "display_stats": [
            ("H", f"{int(b['H'])}"),
            ("R", f"{int(b['R'])}"),
            ("HR", f"{int(b['HR'])}"),
            ("RBI", f"{int(b['RBI'])}"),
            ("SB", f"{int(b['SB'])}"),
            ("OPS", f"{float(b['OPS']):.3f}"),
        ],
    }


def _row_from_pitcher_series(p: pd.Series, rank: int) -> dict:
    ip_whole = int(p["IP"])
    ip_frac = int(round((p["IP"] - ip_whole) * 10))
    ip_disp = f"{ip_whole}.{ip_frac}"
    return {
        "rank": rank,
        "role": "pitcher",
        "mlb_id": str(int(float(p["mlb_id"]))) if pd.notna(p["mlb_id"]) else str(p["mlb_id"]),
        "player_name": str(p.get("player_name", "")),
        "fantasy_team_abbrev": str(p.get("fantasy_team_abbrev", "") or ""),
        "team": str(p.get("team", "") or ""),
        "PerformanceScore": float(p["PerformanceScore"]),
        "display_stats": [
            ("IP", ip_disp),
            ("K", f"{int(p['K'])}"),
            ("W", f"{int(p['W'])}"),
            ("QS", f"{int(p['QS'])}"),
            ("SVHD", f"{int(p['SVHD'])}"),
            ("ERA", f"{float(p['ERA']):.2f}" if pd.notna(p["ERA"]) else "-"),
            ("WHIP", f"{float(p['WHIP']):.2f}" if pd.notna(p["WHIP"]) else "-"),
        ],
    }


def pick_matchup_mvp_top3(
    bat_df: pd.DataFrame,
    pit_df: pd.DataFrame,
    *,
    top_n: int = 3,
) -> tuple[list[dict], list[dict]]:
    """
    Top ``top_n`` batters and pitchers by PerformanceScore (separate pools).
    Each dict includes rank, mlb_id, player_name, fantasy_team_abbrev, team,
    PerformanceScore, display_stats.
    """
    if bat_df.empty and pit_df.empty:
        return [], []

    bat_agg = aggregate_batters(bat_df)
    pit_agg = aggregate_pitchers(pit_df)
    bat_scored = score_batters(bat_agg)
    pit_scored = score_pitchers(pit_agg)

    bat_rows: list[dict] = []
    if not bat_scored.empty:
        for i, (_, b) in enumerate(bat_scored.nlargest(top_n, "PerformanceScore").iterrows(), start=1):
            bat_rows.append(_row_from_batter_series(b, i))

    pit_rows: list[dict] = []
    if not pit_scored.empty:
        for i, (_, p) in enumerate(pit_scored.nlargest(top_n, "PerformanceScore").iterrows(), start=1):
            pit_rows.append(_row_from_pitcher_series(p, i))

    return bat_rows, pit_rows


def mlb_headshot_url(mlb_id: str) -> str:
    return (
        "https://img.mlbstatic.com/mlb-photos/image/upload/"
        "w_200,d_people:generic:headshot:silo:current.png,q_auto:best,f_auto/"
        f"v1/people/{mlb_id}/headshot/silo/current"
    )
