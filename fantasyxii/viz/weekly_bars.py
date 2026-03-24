"""
FantasyXII – Weekly Barplot Grid

One subplot per category comparing all teams for a given week.
Green = above average, orange = below (inverted for ERA/WHIP).

Output: outputs/weekly_barplots/week_XX.png
"""

import os
import re

import matplotlib.pyplot as plt
import pandas as pd
import seaborn as sns

from fantasyxii.config import (
    AVG_CATEGORIES,
    COLORS,
    INVERSE_CATEGORIES,
    VALID_CATEGORIES,
    WEEKLY_BARPLOTS_DIR,
    WEEKLY_STATS_DIR,
    LEAGUE_NAME,
    BRAND_NAME,
    setup_logging,
)

log = setup_logging("weekly_bars")


def _plot_grid(df: pd.DataFrame, week: int, path: str) -> None:
    required = ["Team"] + VALID_CATEGORIES
    if missing := [c for c in required if c not in df.columns]:
        log.error("Missing columns: %s", missing)
        return
    if df.empty:
        log.error("Empty DataFrame")
        return

    bg, tc = COLORS["background"], COLORS["text"]
    green, orange = COLORS["bar"], COLORS["highlight"]

    fig, axes = plt.subplots(5, 3, figsize=(22, 26))
    fig.patch.set_facecolor(bg)
    axes = axes.flatten()

    fig.suptitle(f"{LEAGUE_NAME} Weekly Team Performance – Week {week}",
                 fontsize=32, color=tc, y=0.97)
    fig.text(0.5, 0.94, f"Created by: @{BRAND_NAME} | Data Source: espn_api",
             ha="center", va="top", fontsize=16, color=tc)

    for i, cat in enumerate(VALID_CATEGORIES):
        if i >= len(axes):
            break
        ax = axes[i]
        ax.set_facecolor(bg)

        inv = cat in INVERSE_CATEGORIES
        sdf = df.sort_values(cat, ascending=inv)
        mean = sdf[cat].mean()

        colors = [
            green if (v < mean if inv else v > mean) else orange
            for v in sdf[cat]
        ]
        bars = sns.barplot(x="Team", y=cat, data=sdf, palette=colors, ax=ax)

        for p in bars.patches:
            v = p.get_height()
            label = f"{v:.2f}" if cat in AVG_CATEGORIES else f"{v:.0f}"
            ax.annotate(label, (p.get_x() + p.get_width() / 2, v),
                        ha="center", va="bottom", fontsize=8, color=tc)

        ax.axhline(mean, color=tc, ls="--", lw=1, alpha=0.6, label=f"Mean: {mean:.2f}")
        ax.set_title(cat, color=tc, fontsize=12)
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.tick_params(axis="x", rotation=45, colors=tc)
        ax.tick_params(axis="y", colors=tc)
        ax.legend(loc="upper right", frameon=False, labelcolor=tc)

    for j in range(i + 1, len(axes)):
        fig.delaxes(axes[j])

    plt.tight_layout(rect=[0, 0, 1, 0.94])
    os.makedirs(os.path.dirname(path), exist_ok=True)
    plt.savefig(path, facecolor=bg)
    plt.close()
    log.info("Barplot -> %s", path)


def _latest_week() -> int | None:
    pat = re.compile(r"week_(\d{2})_team_stats\.csv")
    weeks = [int(m.group(1)) for f in WEEKLY_STATS_DIR.iterdir() if (m := pat.match(f.name))]
    return max(weeks) if weeks else None


def main(week: int | None = None, output_path: str | None = None) -> None:
    if week is None:
        week = _latest_week()
    if week is None:
        log.error("No weekly stats found")
        return

    csv = WEEKLY_STATS_DIR / f"week_{week:02}_team_stats.csv"
    if not csv.exists():
        log.error("File not found: %s", csv)
        return
    df = pd.read_csv(csv)
    if df.empty:
        log.error("Week %d CSV empty", week)
        return

    save = output_path or str(WEEKLY_BARPLOTS_DIR / f"week_{week:02}.png")
    _plot_grid(df, week, save)
