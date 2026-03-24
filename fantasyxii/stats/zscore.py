"""
FantasyXII – Z-Score Engine

Two responsibilities in one module:
  1. build_team_zscore_table()  — aggregate weekly stats into per-team z-scores
  2. simulate_week()            — Monte Carlo H2H matchup simulator

Output: data/processed/weekly_predictions_csv/zscore_predictions_weekXX.csv
"""

import os
from typing import Dict, List

import numpy as np
import pandas as pd

from fantasyxii.config import (
    INVERSE_CATEGORIES,
    PREDICTIONS_DIR,
    VALID_CATEGORIES,
    WEEKLY_STATS_DIR,
    setup_logging,
)
from fantasyxii.helpers.dates import infer_next_week
from fantasyxii.helpers.matchups import get_week_matchups

log = setup_logging("zscore")

# ── z-score table builder ────────────────────────────────────────────────

def build_team_zscore_table(
    weeks: List[int],
    stat_categories: List[str],
    data_path: str | None = None,
    weighted: bool = True,
) -> pd.DataFrame:
    """
    Build per-team z-scores across the given weeks.
    Recent weeks are weighted more heavily when *weighted* is True.
    """
    data_path = data_path or str(WEEKLY_STATS_DIR)
    frames: list[pd.DataFrame] = []

    for i, week in enumerate(weeks):
        fp = os.path.join(data_path, f"week_{week:02d}_team_stats.csv")
        if not os.path.exists(fp):
            continue
        df = pd.read_csv(fp)
        df["__w__"] = (i + 1) if weighted else 1
        frames.append(df)

    if not frames:
        raise ValueError("No valid weekly stats files found.")

    full = pd.concat(frames, ignore_index=True)
    for s in stat_categories:
        full[f"{s}_adj"] = full[s] * full["__w__"]

    grouped = full.groupby("Team", as_index=False).sum(numeric_only=True)
    zdf = grouped[["Team"]].copy()
    for s in stat_categories:
        vals = grouped[f"{s}_adj"]
        mu, sigma = vals.mean(), vals.std(ddof=0)
        zdf[f"z_{s}"] = (vals - mu) / sigma if sigma > 0 else 0
    return zdf


# ── simulator constants ──────────────────────────────────────────────────

TIE_EPS: Dict[str, float] = {
    "QS": 0.22, "W": 0.20, "HR": 0.22, "RBI": 0.22, "SVHD": 0.22,
    "R": 0.24, "SB": 0.24, "H": 0.20, "TB": 0.20, "OPS": 0.10,
    "K": 0.26, "ERA": 0.08, "WHIP": 0.08, "K/9": 0.10,
}
TIE_PROB_CUTOFF = 0.18
HIGH_CUT = {"OPS", "ERA", "WHIP", "K/9", "K"}
LOW_CUT = {"QS", "W"}
DEFAULT_SIMS = 1_000


# ── single-matchup sim ──────────────────────────────────────────────────

def _sim_matchup(t1: str, t2: str, zdf: pd.DataFrame, cats: List[str],
                 sims: int = DEFAULT_SIMS) -> dict:
    res = {c: {"t1": 0, "t2": 0, "tie": 0} for c in cats}
    m_ties = 0
    r1 = zdf[zdf["Team"] == t1].iloc[0]
    r2 = zdf[zdf["Team"] == t2].iloc[0]

    for _ in range(sims):
        w1 = w2 = 0
        for c in cats:
            s1 = np.random.normal(r1[f"z_{c}"], 1)
            s2 = np.random.normal(r2[f"z_{c}"], 1)
            diff = (s1 - s2) * (-1 if c in INVERSE_CATEGORIES else 1)
            eps = TIE_EPS.get(c, 0.15)
            if abs(diff) < eps:
                res[c]["tie"] += 1
            elif diff > 0:
                res[c]["t1"] += 1
                w1 += 1
            else:
                res[c]["t2"] += 1
                w2 += 1
        if w1 == w2:
            m_ties += 1

    res["_ties"] = m_ties
    return res


# ── full-week sim ────────────────────────────────────────────────────────

def simulate_week(week: int, zdf: pd.DataFrame, cats: List[str],
                  sims: int = DEFAULT_SIMS) -> pd.DataFrame:
    matchups = get_week_matchups(week)
    log.info("Simulating week %d — %d matchups, %d draws", week, len(matchups), sims)
    rows: list[dict] = []

    for home, away in matchups:
        r = _sim_matchup(home, away, zdf, cats, sims)
        hd = sum(r[c]["t1"] for c in cats)
        ad = sum(r[c]["t2"] for c in cats)
        mt = r["_ties"]
        total = len(cats) * sims

        hp = hd / total * 100
        ap = ad / total * 100
        tp = mt / sims * 100
        s = hp + ap + tp
        hp, ap, tp = [x / s * 100 for x in (hp, ap, tp)]

        cr = {"home": 0, "away": 0, "tie": 0}
        for c in cats:
            t1, t2, ties = r[c]["t1"], r[c]["t2"], r[c]["tie"]
            eff = 0.20 if c in HIGH_CUT else 0.115 if c in LOW_CUT else TIE_PROB_CUTOFF
            if ties / sims >= eff:
                cr["tie"] += 1
            elif t1 > t2:
                cr["home"] += 1
            else:
                cr["away"] += 1

        if cr["home"] > cr["away"]:
            winner, x, y = home, cr["home"], cr["away"]
        elif cr["away"] > cr["home"]:
            winner, x, y = away, cr["away"], cr["home"]
        else:
            winner, x, y = "Tied", cr["home"], cr["away"]

        rows.append({
            "Home Team": home, "Away Team": away,
            "Home Win %": round(hp, 2), "Away Win %": round(ap, 2),
            "Tie %": round(tp, 2),
            "Probable Winner": winner,
            "Most Likely X-Y-Z": f"{x}-{y}-{cr['tie']}",
        })

    return pd.DataFrame(rows)


# ── public entry point ───────────────────────────────────────────────────

def main(week: int | None = None, weeks: list[int] | None = None,
         cats: list[str] | None = None, output: str | None = None,
         sims: int = DEFAULT_SIMS) -> None:
    if week is None:
        week = infer_next_week()
        log.info("Inferred prediction week: %d", week)

    weeks = weeks or list(range(1, week))
    cats = cats or list(VALID_CATEGORIES)

    zdf = build_team_zscore_table(weeks, cats)
    preds = simulate_week(week, zdf, cats, sims)

    out = output or str(PREDICTIONS_DIR / f"zscore_predictions_week{week:02}.csv")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    preds.to_csv(out, index=False)
    log.info("Predictions -> %s", out)
    print(preds.to_string(index=False))
