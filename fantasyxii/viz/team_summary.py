"""
FantasyXII – Cumulative Team Summary

Decile-based team summary with Power Rank, exported as a branded PNG.
Output: outputs/weekly_table_images/team_summary_cumulative.png
"""

import os
import re

import matplotlib.colors as mcolors
import pandas as pd
from dataframe_image import export as dfi_export

from fantasyxii.config import (
    AVG_CATEGORIES,
    COLORS,
    INVERSE_CATEGORIES,
    SUM_CATEGORIES,
    TEAM_ALIASES,
    WEEKLY_STATS_DIR,
    WEEKLY_TABLE_IMAGES_DIR,
    setup_logging,
)
from fantasyxii.viz.branding import apply_table_styling

log = setup_logging("team_summary")

ALL_CATS = SUM_CATEGORIES + AVG_CATEGORIES

CMAP = mcolors.LinearSegmentedColormap.from_list(
    "malli_green", [COLORS["background"], COLORS["accent"], COLORS["bar"]]
)

DEFAULT_OUT = str(WEEKLY_TABLE_IMAGES_DIR / "team_summary_cumulative.png")


def _load_all_weeks() -> pd.DataFrame:
    pat = re.compile(r"week_(\d{2})_team_stats\.csv")
    dfs: list[pd.DataFrame] = []
    for f in sorted(WEEKLY_STATS_DIR.iterdir()):
        m = pat.match(f.name)
        if not m:
            continue
        df = pd.read_csv(f)
        df["Week"] = int(m.group(1))
        dfs.append(df)
    if not dfs:
        raise FileNotFoundError("No weekly team stat files found.")
    out = pd.concat(dfs, ignore_index=True)
    if TEAM_ALIASES:
        out["Team"] = out["Team"].replace(TEAM_ALIASES)
    return out


def _summarize(df: pd.DataFrame) -> pd.DataFrame:
    s = df.groupby("Team")[SUM_CATEGORIES].sum().reset_index()
    a = df.groupby("Team")[AVG_CATEGORIES].mean().reset_index()
    return pd.merge(s, a, on="Team")


def _bucketize(series: pd.Series, inverse: bool = False) -> pd.Series:
    ranks = series.rank(pct=True, ascending=not inverse)
    return pd.cut(ranks, bins=[i / 10 for i in range(11)], labels=range(1, 11)).astype(int)


def _score(df: pd.DataFrame) -> pd.DataFrame:
    sc = pd.DataFrame(index=df.index)
    for c in ALL_CATS:
        sc[c] = _bucketize(df[c], inverse=(c in INVERSE_CATEGORIES))
    df = df.copy()
    df["PerformanceScore"] = sc.sum(axis=1)
    df["Power Rank"] = df["PerformanceScore"].rank(method="min", ascending=False).astype(int)
    return df.sort_values("PerformanceScore", ascending=False).set_index("Power Rank")


def _style(df: pd.DataFrame, week: int):
    styled = df.drop(columns=["PerformanceScore"]).style
    for col in df.drop(columns=["PerformanceScore"]).select_dtypes(include="number").columns:
        if col != "Power Rank":
            gmap = -df[col] if col in INVERSE_CATEGORIES else df[col]
            styled = styled.background_gradient(cmap=CMAP, subset=[col], gmap=gmap)
    styled = (
        styled
        .format("{:.3f}", subset=list(AVG_CATEGORIES))
        .format("{:.0f}", subset=list(SUM_CATEGORIES))
        .hide(axis="index")
    )
    return apply_table_styling(styled, title="Cumulative Team Summary",
                               latest_week=week, data_source="espn_api")


def main(output_path: str = DEFAULT_OUT, week: int | None = None) -> None:
    df = _load_all_weeks()
    if week is not None:
        df = df[df["Week"] <= week]
    latest = int(df["Week"].max())
    scored = _score(_summarize(df)).reset_index()
    styled = _style(scored, latest)
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    dfi_export(styled, output_path)
    log.info("Team summary -> %s", output_path)
