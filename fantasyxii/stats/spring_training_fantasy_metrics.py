"""
Fantasy-style stats for spring training, merging:
  • Statcast Parquet (PA, AB, H, HR, TB, BB, SO, OPS)
  • Live-feed boxscore (R, RBI, SB, W, QS, ERA, WHIP, SVHD, IP from official notation)

Join key: MLB player id.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# ─── display column orders (matches fantasy H2H categories) ──────────────────

BATTER_COLS  = ["Player", "G", "PA", "AB", "H", "R", "HR", "TB", "RBI", "SB", "BB", "SO", "OPS"]
PITCHER_COLS = ["Player", "G", "GS", "IP", "W", "QS", "SV", "HLD", "SVHD", "K", "BB", "H", "HR", "ERA", "WHIP", "K/9"]
CHART_BAT_METRICS  = ["PA", "H", "HR", "TB", "R", "RBI", "SB", "OPS"]
CHART_PIT_METRICS  = ["IP", "K", "W", "QS", "SVHD", "ERA", "WHIP"]


# ─── Statcast-derived helpers (Parquet) ──────────────────────────────────────

def _outs_recorded_on_event(ev: str) -> float:
    if ev in ("grounded_into_double_play", "double_play",
              "strikeout_double_play", "sac_fly_double_play"):
        return 2.0
    if ev in ("strikeout", "field_out", "force_out",
              "fielders_choice_out", "sac_fly", "sac_bunt", "fielders_choice"):
        return 1.0
    return 0.0


def compute_parquet_batter_stats(pa_end: pd.DataFrame) -> pd.DataFrame:
    """
    PA-level stats from Statcast Parquet (PA-end rows).
    Returns mlb_id-level aggregates for: PA, AB, H, HR, TB, BB, SO, OBP, SLG, OPS.
    """
    df = pa_end.copy()
    ev = df["events"].astype(str)
    df["H"]   = ev.isin(["single", "double", "triple", "home_run"]).astype(int)
    df["HR"]  = (ev == "home_run").astype(int)
    df["BB"]  = ev.isin(["walk", "intent_walk"]).astype(int)
    df["HBP"] = (ev == "hit_by_pitch").astype(int)
    df["SO"]  = (ev == "strikeout").astype(int)
    df["SF"]  = ev.str.contains("sac_fly", case=False, na=False).astype(int)
    df["SH"]  = (ev == "sac_bunt").astype(int)
    df["1B"]  = (ev == "single").astype(int)
    df["2B"]  = (ev == "double").astype(int)
    df["3B"]  = (ev == "triple").astype(int)
    df["PA"]  = 1
    df["AB"]  = (1 - df["BB"] - df["HBP"] - df["SF"] - df["SH"]).clip(lower=0)
    df["TB"]  = df["1B"] + 2*df["2B"] + 3*df["3B"] + 4*df["HR"]

    g = df.groupby("batter", as_index=False).agg(
        PA=("PA", "sum"), AB=("AB", "sum"), H=("H", "sum"),
        HR=("HR", "sum"), TB=("TB", "sum"),
        BB=("BB", "sum"), SO=("SO", "sum"),
        HBP=("HBP", "sum"), SF=("SF", "sum"),
    )
    den = g["AB"] + g["BB"] + g["HBP"] + g["SF"]
    g["OBP"] = np.where(den > 0, (g["H"] + g["BB"] + g["HBP"]) / den, np.nan)
    g["SLG"] = np.where(g["AB"] > 0, g["TB"] / g["AB"], np.nan)
    g["OPS"] = g["OBP"] + g["SLG"]
    g["AVG"] = np.where(g["AB"] > 0, g["H"] / g["AB"], np.nan)
    g = g.rename(columns={"batter": "mlb_id"})
    g["mlb_id"] = g["mlb_id"].astype(int)
    return g


def compute_parquet_pitcher_stats(full_df: pd.DataFrame) -> pd.DataFrame:
    """
    Pitching stats from Statcast Parquet (event-level, including IP via outs mapping).
    """
    df = full_df.copy()
    ev = df["events"].astype(str)
    df["is_pa_end"] = ev.notna() & (ev.str.len() > 0)
    pa_end = df[df["is_pa_end"]].copy()
    pa_end["_outs"] = pa_end["events"].map(_outs_recorded_on_event)
    evp = pa_end["events"].astype(str)
    pa_end["_k"]  = (evp == "strikeout").astype(int)
    pa_end["_bb"] = evp.isin(["walk", "intent_walk", "hit_by_pitch"]).astype(int)
    pa_end["_h"]  = evp.isin(["single", "double", "triple", "home_run"]).astype(int)
    pa_end["_hr"] = (evp == "home_run").astype(int)
    g = pa_end.groupby("pitcher", as_index=False).agg(
        BF=("events", "count"), K=("_k", "sum"),
        BB=("_bb", "sum"), H=("_h", "sum"), HR=("_hr", "sum"),
        outs=("_outs", "sum"),
    )
    g["IP"] = g["outs"] / 3.0
    g = g.rename(columns={"pitcher": "mlb_id"})
    g["mlb_id"] = g["mlb_id"].astype(int)
    return g


# ─── merge Parquet + live-feed ────────────────────────────────────────────────

def merge_batter_stats(
    parquet_bat: pd.DataFrame,
    live_bat: pd.DataFrame,
) -> pd.DataFrame:
    """
    Merge Parquet (PA, AB, H, HR, TB, BB, SO, OPS, AVG) with live feed (R, RBI, SB, G).
    Live feed is the authoritative source for counting stats; Parquet adds Statcast metrics.
    """
    if parquet_bat.empty and live_bat.empty:
        return pd.DataFrame()
    if parquet_bat.empty:
        return live_bat
    if live_bat.empty:
        return parquet_bat

    live_keep = ["mlb_id", "G", "R", "RBI", "SB", "CS"]
    merge = parquet_bat.merge(live_bat[live_keep], on="mlb_id", how="left")
    merge["R"]   = merge["R"].fillna(0).astype(int)
    merge["RBI"] = merge["RBI"].fillna(0).astype(int)
    merge["SB"]  = merge["SB"].fillna(0).astype(int)
    merge["CS"]  = merge["CS"].fillna(0).astype(int)
    merge["G"]   = merge["G"].fillna(0).astype(int)
    return merge


def merge_pitcher_stats(
    parquet_pit: pd.DataFrame,
    live_pit: pd.DataFrame,
) -> pd.DataFrame:
    """
    Merge Parquet (BF, K, BB, H, HR) with live feed (IP, W, QS, SV, HLD, SVHD, ERA, WHIP, K/9).
    Live feed IP/ERA/WHIP used when available; Parquet BF/K/BB fallback.
    """
    if parquet_pit.empty and live_pit.empty:
        return pd.DataFrame()
    if parquet_pit.empty:
        return live_pit
    if live_pit.empty:
        return parquet_pit

    live_keep = ["mlb_id", "G", "GS", "W", "L", "QS", "SV", "HLD", "SVHD",
                 "IP", "ER", "ERA", "WHIP", "K/9", "BF", "K", "BB", "H", "HR"]
    avail = [c for c in live_keep if c in live_pit.columns]
    merge = parquet_pit.merge(live_pit[avail], on="mlb_id", how="left", suffixes=("_pq", "_lf"))
    # prefer live feed columns when available
    for col in ["IP", "BF", "K", "BB", "H", "HR", "ERA", "WHIP", "K/9"]:
        lf = f"{col}_lf"
        pq = f"{col}_pq"
        if lf in merge.columns and pq in merge.columns:
            merge[col] = merge[lf].where(merge[lf].notna(), merge[pq])
            merge.drop(columns=[lf, pq], inplace=True)
        elif lf in merge.columns:
            merge.rename(columns={lf: col}, inplace=True)
        elif pq in merge.columns:
            merge.rename(columns={pq: col}, inplace=True)
    for col in ["G", "GS", "W", "L", "QS", "SV", "HLD", "SVHD"]:
        if col in merge.columns:
            merge[col] = merge[col].fillna(0).astype(int)
    return merge


# ─── join to fantasy rosters ─────────────────────────────────────────────────

def join_fantasy_rosters(
    bat: pd.DataFrame,
    pit: pd.DataFrame,
    resolved: list[dict],
    registry: dict[int, str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Attach fantasy team / display name to batter and pitcher rows."""
    bat_idx = bat.set_index("mlb_id") if not bat.empty else pd.DataFrame()
    pit_idx = pit.set_index("mlb_id") if not pit.empty else pd.DataFrame()

    rows_b: list[dict] = []
    rows_p: list[dict] = []
    for r in resolved:
        raw_mid = r.get("mlb_id")
        if raw_mid is None:
            continue
        mid = int(raw_mid)
        base = {
            "fantasy_team":   r.get("fantasy_team", ""),
            "fantasy_abbrev": r.get("fantasy_abbrev", ""),
            "player_name":    r.get("name", ""),
            "espn_pro":       r.get("pro_team", ""),
            "display_name":   registry.get(mid, r.get("name", str(mid))),
        }
        if not bat_idx.empty and mid in bat_idx.index:
            row = dict(base)
            row.update(bat_idx.loc[mid].to_dict() if not isinstance(bat_idx.loc[mid], pd.DataFrame) else bat_idx.loc[mid].iloc[0].to_dict())
            row["mlb_id"] = mid
            rows_b.append(row)
        if not pit_idx.empty and mid in pit_idx.index:
            row = dict(base)
            row.update(pit_idx.loc[mid].to_dict() if not isinstance(pit_idx.loc[mid], pd.DataFrame) else pit_idx.loc[mid].iloc[0].to_dict())
            row["mlb_id"] = mid
            rows_p.append(row)

    return pd.DataFrame(rows_b), pd.DataFrame(rows_p)


# ─── team aggregates ─────────────────────────────────────────────────────────

def _abbrev_from_name(name: str) -> str:
    """Generate a short abbreviation from a fantasy team name (max 4 chars)."""
    words = name.upper().split()
    if len(words) == 1:
        return words[0][:4]
    return "".join(w[0] for w in words)[:4]


def aggregate_fantasy_team_batting(bdf: pd.DataFrame) -> pd.DataFrame:
    if bdf.empty:
        return pd.DataFrame()
    num = ["PA", "AB", "H", "R", "HR", "TB", "RBI", "SB", "BB", "SO"]
    present = [c for c in num if c in bdf.columns]
    # preserve abbrev
    group_cols = ["fantasy_team"]
    abbrev_map: dict[str, str] = {}
    if "fantasy_abbrev" in bdf.columns:
        abbrev_map = bdf.groupby("fantasy_team")["fantasy_abbrev"].first().to_dict()
    g = bdf.groupby(group_cols, as_index=False)[present].sum()
    if "AB" in g and "BB" in g and "H" in g:
        hbp = bdf.groupby("fantasy_team")["HBP"].sum().reindex(g["fantasy_team"]).fillna(0).values if "HBP" in bdf.columns else 0
        sf  = bdf.groupby("fantasy_team")["SF"].sum().reindex(g["fantasy_team"]).fillna(0).values if "SF" in bdf.columns else 0
        den = g["AB"] + g["BB"] + hbp + sf
        g["OBP"] = np.where(den > 0, (g["H"] + g["BB"] + hbp) / den, np.nan)
        g["SLG"] = np.where(g["AB"] > 0, g["TB"] / g["AB"], np.nan)
        g["OPS"] = g["OBP"] + g["SLG"]
    g["abbrev"] = g["fantasy_team"].map(
        lambda t: abbrev_map.get(t) or _abbrev_from_name(t)
    )
    return g.sort_values("PA", ascending=False).reset_index(drop=True)


def aggregate_fantasy_team_pitching(pdf: pd.DataFrame) -> pd.DataFrame:
    if pdf.empty:
        return pd.DataFrame()
    num = ["IP", "BF", "K", "BB", "W", "QS", "SV", "HLD", "SVHD", "ER", "H"]
    present = [c for c in num if c in pdf.columns]
    abbrev_map: dict[str, str] = {}
    if "fantasy_abbrev" in pdf.columns:
        abbrev_map = pdf.groupby("fantasy_team")["fantasy_abbrev"].first().to_dict()
    g = pdf.groupby("fantasy_team", as_index=False)[present].sum()
    if "IP" in g and "ER" in g:
        g["ERA"]  = np.where(g["IP"] > 0, (g["ER"] * 9.0) / g["IP"], np.nan)
    if "IP" in g and "BB" in g and "H" in g:
        g["WHIP"] = np.where(g["IP"] > 0, (g["BB"] + g["H"]) / g["IP"], np.nan)
    if "K" in g and "IP" in g:
        g["K/9"]  = np.where(g["IP"] > 0, (g["K"] * 9.0) / g["IP"], np.nan)
    g["abbrev"] = g["fantasy_team"].map(
        lambda t: abbrev_map.get(t) or _abbrev_from_name(t)
    )
    return g.sort_values("IP", ascending=False).reset_index(drop=True)


def merge_fantasy_team_totals(bat_tot: pd.DataFrame, pit_tot: pd.DataFrame) -> pd.DataFrame:
    if bat_tot.empty and pit_tot.empty:
        return pd.DataFrame()
    if bat_tot.empty:
        return pit_tot
    if pit_tot.empty:
        return bat_tot
    # merge on both key columns; abbrev comes from batting side preferentially
    merged = bat_tot.merge(pit_tot, on="fantasy_team", how="outer", suffixes=("", "_pit"))
    if "abbrev" not in merged.columns and "abbrev_pit" in merged.columns:
        merged["abbrev"] = merged["abbrev_pit"]
    elif "abbrev_pit" in merged.columns:
        merged["abbrev"] = merged["abbrev"].fillna(merged["abbrev_pit"])
        merged.drop(columns=["abbrev_pit"], inplace=True)
    return merged
