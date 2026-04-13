"""
FantasyXII – Weekly Barplot Grid

One subplot per category comparing all teams for a given week.
Green = above average, orange = below (inverted for ERA/WHIP).

Output: outputs/weekly_barplots/week_XX.png
"""

import os
import re

import matplotlib

matplotlib.use("Agg")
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
from fantasyxii.viz.carousel_footer import draw_carousel_footer

log = setup_logging("weekly_bars")


def _plot_grid(
    df: pd.DataFrame,
    week: int,
    path: str,
    *,
    carousel_matchup: int | None = None,
    carousel_slide: str | None = None,
) -> None:
    required = ["Team"] + VALID_CATEGORIES
    if missing := [c for c in required if c not in df.columns]:
        log.error("Missing columns: %s", missing)
        return
    if df.empty:
        log.error("Empty DataFrame")
        return

    bg, tc = COLORS["background"], COLORS["text"]
    green, orange = COLORS["bar"], COLORS["highlight"]
    use_horizontal = carousel_matchup is not None

    fig, axes = plt.subplots(
        5,
        3,
        figsize=(27, 31) if use_horizontal else (24, 28),
        dpi=220,
    )
    fig.patch.set_facecolor(bg)
    axes = axes.flatten()

    period_label = f"Matchup {week}" if carousel_matchup is not None else f"Week {week}"
    if use_horizontal:
        fig.suptitle(
            f"{LEAGUE_NAME} Weekly Team Performance – {period_label}",
            fontsize=26,
            color=tc,
            weight="bold",
            y=0.992,
        )
        fig.text(
            0.5,
            0.965,
            "Green = above mean · Orange = below · Dashed line = league mean",
            ha="center",
            va="top",
            fontsize=11.5,
            color=COLORS["footer_fg"],
            style="italic",
        )
    else:
        fig.suptitle(
            f"{LEAGUE_NAME} Weekly Team Performance – {period_label}",
            fontsize=28,
            color=tc,
            y=0.98,
        )
        fig.text(
            0.5,
            0.935,
            f"Created by: @{BRAND_NAME} | Data Source: espn_api",
            ha="center",
            va="top",
            fontsize=14,
            color=tc,
        )
        fig.text(
            0.5,
            0.928,
            "Green = better than league mean · Orange = below · Dashed = mean",
            ha="center",
            va="top",
            fontsize=11,
            color=COLORS["footer_fg"],
            style="italic",
        )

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
        color_map = dict(zip(sdf["Team"].astype(str), colors))

        if use_horizontal:
            bars = sns.barplot(
                data=sdf,
                y="Team",
                x=cat,
                hue="Team",
                palette=color_map,
                legend=False,
                ax=ax,
                orient="h",
            )
            patches = list(ax.patches)
            if inv:
                label_these = patches[: min(3, len(patches))]
            else:
                label_these = patches[-min(3, len(patches)) :]
            for p in label_these:
                w = p.get_width()
                label = f"{w:.2f}" if cat in AVG_CATEGORIES else f"{w:.0f}"
                ax.annotate(
                    label,
                    (w, p.get_y() + p.get_height() / 2),
                    ha="left",
                    va="center",
                    fontsize=10 if use_horizontal else 9,
                    color=tc,
                    xytext=(4, 0),
                    textcoords="offset points",
                )
            ax.axvline(mean, color=tc, ls="--", lw=1.2, alpha=0.65)
            ax.set_xlabel("")
            ax.set_ylabel("")
            ax.tick_params(axis="y", colors=tc, labelsize=12 if use_horizontal else 11)
            ax.tick_params(axis="x", colors=tc, labelsize=10 if use_horizontal else 9)
        else:
            bars = sns.barplot(
                x="Team",
                y=cat,
                data=sdf,
                hue="Team",
                palette=color_map,
                legend=False,
                ax=ax,
            )
            patches = list(bars.patches)
            if inv:
                label_these = patches[: min(3, len(patches))]
            else:
                label_these = patches[-min(3, len(patches)) :]
            for p in label_these:
                v = p.get_height()
                label = f"{v:.2f}" if cat in AVG_CATEGORIES else f"{v:.0f}"
                ax.annotate(
                    label,
                    (p.get_x() + p.get_width() / 2, v),
                    ha="center",
                    va="bottom",
                    fontsize=9,
                    color=tc,
                )
            ax.axhline(mean, color=tc, ls="--", lw=1.2, alpha=0.65)
            ax.set_xlabel("")
            ax.set_ylabel("")
            ax.tick_params(axis="x", rotation=40, colors=tc, labelsize=10)
            ax.tick_params(axis="y", colors=tc, labelsize=9)

        ax.set_title(cat, color=tc, fontsize=15 if use_horizontal else 14, weight="bold")

    for j in range(i + 1, len(axes)):
        fig.delaxes(axes[j])

    os.makedirs(os.path.dirname(path), exist_ok=True)
    if use_horizontal and carousel_slide:
        plt.subplots_adjust(
            left=0.065,
            right=0.985,
            top=0.94,
            bottom=0.078,
            hspace=0.36,
            wspace=0.34,
        )
        draw_carousel_footer(
            fig,
            matchup=carousel_matchup,
            slide=carousel_slide,
            y=0.032,
            fontsize=13,
        )
        plt.savefig(path, facecolor=bg, dpi=220, bbox_inches=None)
    else:
        rect_top = 0.88
        plt.tight_layout(rect=[0, 0, 1, rect_top])
        plt.savefig(path, facecolor=bg, dpi=200, bbox_inches="tight")
    plt.close()
    log.info("Barplot -> %s", path)


def _latest_week() -> int | None:
    pat = re.compile(r"week_(\d{2})_team_stats\.csv")
    weeks = [int(m.group(1)) for f in WEEKLY_STATS_DIR.iterdir() if (m := pat.match(f.name))]
    return max(weeks) if weeks else None


def main(
    week: int | None = None,
    output_path: str | None = None,
    *,
    carousel_matchup: int | None = None,
    carousel_slide: str | None = None,
) -> None:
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
    _plot_grid(
        df,
        week,
        save,
        carousel_matchup=carousel_matchup,
        carousel_slide=carousel_slide,
    )
