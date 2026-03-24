"""
Parse MLB live-feed JSON.gz files from the Mallitalytics warehouse.

  {MLB_WAREHOUSE_ROOT}/mlb/2026/spring_training/raw/game_*_feed_live.json.gz

Extracts per-game player stats (batting + pitching) and aggregates season totals
for all categories missing from the Statcast Parquet (R, RBI, SB, W, L, SV, HLD,
ERA, WHIP, QS, SVHD, IP from official IP notation).
"""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from fantasyxii.config import setup_logging

log = setup_logging("spring_st_live")

# ─── helpers ─────────────────────────────────────────────────────────────────

def _ip_str_to_float(ip: str | float | None) -> float:
    """
    Convert MLB IP string like '6.2' (6 innings + 2 outs = 6.667) to a float.
    """
    try:
        s = str(ip or "0")
        if "." in s:
            whole, thirds = s.split(".", 1)
            return int(whole) + int(thirds) / 3.0
        return float(s)
    except (ValueError, AttributeError):
        return 0.0


def _raw_feed_dir() -> Path | None:
    root = os.getenv("MLB_WAREHOUSE_ROOT")
    if not root:
        return None
    p = Path(root).expanduser() / "mlb" / "2026" / "spring_training" / "raw"
    return p if p.is_dir() else None


# ─── single game parser ───────────────────────────────────────────────────────

def _parse_game(path: Path) -> tuple[list[dict], list[dict]]:
    """
    Returns (batting_rows, pitching_rows) where each row is one player's stats
    in this game.
    """
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            d = json.load(f)
    except Exception as exc:
        log.warning("Skipping %s: %s", path.name, exc)
        return [], []

    try:
        game_pk = int(d.get("gamePk", 0))
        game_date = d.get("gameData", {}).get("datetime", {}).get("officialDate", "")
        bs = d["liveData"]["boxscore"]
    except (KeyError, TypeError):
        return [], []

    decisions = d.get("liveData", {}).get("decisions", {})
    winner_id = decisions.get("winner", {}).get("id")

    bat_rows: list[dict] = []
    pit_rows: list[dict] = []

    for side in ("home", "away"):
        try:
            team_data = bs["teams"][side]
        except (KeyError, TypeError):
            continue

        pitcher_ids: list[int] = [
            int(x) for x in (team_data.get("pitchers") or [])
        ]

        for pid_key, pdata in (team_data.get("players") or {}).items():
            try:
                pid = int(pdata["person"]["id"])
            except (KeyError, TypeError, ValueError):
                continue

            # ── batting ──────────────────────────────────────────────────────
            b = pdata.get("stats", {}).get("batting") or {}
            if b and b.get("gamesPlayed", 0) > 0:
                bat_rows.append(
                    {
                        "game_pk": game_pk,
                        "game_date": game_date,
                        "mlb_id": pid,
                        "side": side,
                        "G": 1,
                        "AB": int(b.get("atBats") or 0),
                        "PA": int(b.get("plateAppearances") or 0),
                        "H": int(b.get("hits") or 0),
                        "R": int(b.get("runs") or 0),
                        "HR": int(b.get("homeRuns") or 0),
                        "TB": int(b.get("totalBases") or 0),
                        "RBI": int(b.get("rbi") or 0),
                        "SB": int(b.get("stolenBases") or 0),
                        "CS": int(b.get("caughtStealing") or 0),
                        "BB": int(b.get("baseOnBalls") or 0),
                        "IBB": int(b.get("intentionalWalks") or 0),
                        "HBP": int(b.get("hitByPitch") or 0),
                        "SF": int(b.get("sacFlies") or 0),
                        "SO": int(b.get("strikeOuts") or 0),
                        "GIDP": int(b.get("groundIntoDoublePlay") or 0),
                    }
                )

            # ── pitching ─────────────────────────────────────────────────────
            p_stat = pdata.get("stats", {}).get("pitching") or {}
            if p_stat and p_stat.get("gamesPlayed", 0) > 0:
                ip_float = _ip_str_to_float(p_stat.get("inningsPitched"))
                er = int(p_stat.get("earnedRuns") or 0)
                gs = int(p_stat.get("gamesStarted") or 0)
                qs = 1 if (gs == 1 and ip_float >= 6.0 and er <= 3) else 0
                svhd = int(p_stat.get("saves") or 0) + int(p_stat.get("holds") or 0)
                pit_rows.append(
                    {
                        "game_pk": game_pk,
                        "game_date": game_date,
                        "mlb_id": pid,
                        "side": side,
                        "G": 1,
                        "GS": gs,
                        "W": 1 if pid == winner_id and int(p_stat.get("wins") or 0) else int(p_stat.get("wins") or 0),
                        "L": int(p_stat.get("losses") or 0),
                        "SV": int(p_stat.get("saves") or 0),
                        "HLD": int(p_stat.get("holds") or 0),
                        "SVHD": svhd,
                        "BS": int(p_stat.get("blownSaves") or 0),
                        "IP": ip_float,
                        "H": int(p_stat.get("hits") or 0),
                        "ER": er,
                        "R": int(p_stat.get("runs") or 0),
                        "HR": int(p_stat.get("homeRuns") or 0),
                        "BB": int(p_stat.get("baseOnBalls") or 0),
                        "K": int(p_stat.get("strikeOuts") or 0),
                        "HBP": int(p_stat.get("hitByPitch") or 0),
                        "QS": qs,
                        "BF": int(p_stat.get("battersFaced") or 0),
                    }
                )

    return bat_rows, pit_rows


# ─── aggregate all games ─────────────────────────────────────────────────────

def load_live_feed_stats(
    raw_dir: Path | str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Parse every ``game_*_feed_live.json.gz`` in *raw_dir* (default: from env).

    Returns ``(bat_df, pit_df)`` with season totals per ``mlb_id``.
    """
    rdir = Path(raw_dir) if raw_dir else _raw_feed_dir()
    if not rdir or not rdir.is_dir():
        raise FileNotFoundError(
            "Live feed raw dir not found. Set MLB_WAREHOUSE_ROOT in .env.\n"
            f"(resolved: {rdir!r})"
        )

    files = sorted(rdir.glob("game_*_feed_live.json.gz"))
    log.info("Parsing %d live-feed files from %s …", len(files), rdir)

    all_bat: list[dict] = []
    all_pit: list[dict] = []
    for fpath in files:
        br, pr = _parse_game(fpath)
        all_bat.extend(br)
        all_pit.extend(pr)

    log.info("  → %d batting rows, %d pitching rows", len(all_bat), len(all_pit))

    if not all_bat and not all_pit:
        return pd.DataFrame(), pd.DataFrame()

    # ── batting season totals ─────────────────────────────────────────────────
    bat_df = pd.DataFrame()
    if all_bat:
        braw = pd.DataFrame(all_bat)
        bat_cols = ["G", "AB", "PA", "H", "R", "HR", "TB", "RBI", "SB", "CS",
                    "BB", "IBB", "HBP", "SF", "SO", "GIDP"]
        bat_df = braw.groupby("mlb_id", as_index=False)[bat_cols].sum()
        den = bat_df["AB"] + bat_df["BB"] + bat_df["HBP"] + bat_df["SF"]
        bat_df["OBP"] = np.where(den > 0, (bat_df["H"] + bat_df["BB"] + bat_df["HBP"]) / den, np.nan)
        bat_df["SLG"] = np.where(bat_df["AB"] > 0, bat_df["TB"] / bat_df["AB"], np.nan)
        bat_df["OPS"] = bat_df["OBP"] + bat_df["SLG"]
        bat_df["AVG"] = np.where(bat_df["AB"] > 0, bat_df["H"] / bat_df["AB"], np.nan)

    # ── pitching season totals ────────────────────────────────────────────────
    pit_df = pd.DataFrame()
    if all_pit:
        praw = pd.DataFrame(all_pit)
        pit_cols = ["G", "GS", "W", "L", "SV", "HLD", "SVHD", "BS",
                    "IP", "H", "ER", "R", "HR", "BB", "K", "HBP", "QS", "BF"]
        pit_df = praw.groupby("mlb_id", as_index=False)[pit_cols].sum()
        pit_df["ERA"] = np.where(pit_df["IP"] > 0, (pit_df["ER"] * 9.0) / pit_df["IP"], np.nan)
        pit_df["WHIP"] = np.where(pit_df["IP"] > 0, (pit_df["BB"] + pit_df["H"]) / pit_df["IP"], np.nan)
        pit_df["K/9"] = np.where(pit_df["IP"] > 0, (pit_df["K"] * 9.0) / pit_df["IP"], np.nan)
        pit_df["K%"] = np.where(pit_df["BF"] > 0, pit_df["K"] / pit_df["BF"], np.nan)
        pit_df["BB%"] = np.where(pit_df["BF"] > 0, pit_df["BB"] / pit_df["BF"], np.nan)

    return bat_df, pit_df
