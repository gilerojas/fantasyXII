"""
FantasyXII – Weekly Recap Generator

Generates: top/worst performers image, markdown, and CSVs — with historical
record comparison when enough data exists.

Outputs:
  outputs/weekly_table_images/week_XX_recap.png
  data/processed/records/week_XX_top.csv / week_XX_worst.csv / week_XX_summary.md
"""

import glob
import os

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.table import Table

from fantasyxii.config import (
    AVG_CATEGORIES,
    COLORS,
    BRAND_NAME,
    LEAGUE_NAME,
    RECORD_HISTORY_MIN_WEEK,
    RECORDS_DIR,
    WEEKLY_STATS_DIR,
    WEEKLY_TABLE_IMAGES_DIR,
    setup_logging,
)
from fantasyxii.viz.carousel_footer import draw_carousel_footer
from fantasyxii.stats.weekly_records import analyze_weekly_records

log = setup_logging("weekly_report")

FLOAT_CATS = set(AVG_CATEGORIES)

_TABLE_EDGE = "#D0CCC4"


def _soften_table_edges(table: Table) -> None:
    for cell in table.get_celld().values():
        cell.set_edgecolor(_TABLE_EDGE)
        cell.set_linewidth(0.45)


# ── data loading ─────────────────────────────────────────────────────────

def _latest_week() -> int | None:
    files = glob.glob(str(WEEKLY_STATS_DIR / "week_*_team_stats.csv"))
    weeks = [int(os.path.basename(f).split("_")[1]) for f in files
             if os.path.basename(f).split("_")[1].isdigit()]
    return max(weeks) if weeks else None


def _load_week(week: int) -> pd.DataFrame:
    return pd.read_csv(WEEKLY_STATS_DIR / f"week_{week:02d}_team_stats.csv")


def _load_history(up_to: int) -> pd.DataFrame:
    """Weeks ``RECORD_HISTORY_MIN_WEEK`` .. ``up_to``-1 (skip short / opener matchup 1 by default)."""
    dfs = []
    start = max(1, RECORD_HISTORY_MIN_WEEK)
    for w in range(start, up_to):
        try:
            dfs.append(_load_week(w))
        except FileNotFoundError:
            pass
    return pd.concat(dfs, ignore_index=True) if dfs else pd.DataFrame()


# ── markdown export ──────────────────────────────────────────────────────

def _save_markdown(week: int, top: pd.DataFrame, worst: pd.DataFrame) -> None:
    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    path = RECORDS_DIR / f"week_{week:02d}_summary.md"
    with open(path, "w") as f:
        f.write(f"# Weekly Summary – Week {week}\n\n")
        f.write("## Top Performers\n\n")
        f.write(top.to_markdown(index=False, floatfmt=".3f"))
        f.write("\n\n## Worst Performers\n\n")
        f.write(worst.to_markdown(index=False, floatfmt=".3f"))
        f.write("\n\n### Most Categories Won\n\n")
        f.write(top.groupby("Team").size().reset_index(name="Count").to_markdown(index=False))
        f.write("\n\n### Most Categories Lost\n\n")
        f.write(worst.groupby("Team").size().reset_index(name="Count").to_markdown(index=False))
    log.info("Markdown saved: %s", path)


# ── image rendering ──────────────────────────────────────────────────────

def _render_image(
    top: pd.DataFrame,
    worst: pd.DataFrame,
    week: int,
    *,
    carousel_matchup: int | None = None,
    carousel_slide: str | None = None,
) -> None:
    bg = COLORS["background"]
    tc = COLORS["text"]
    record_kw = {"RECORD", "TIED RECORD"}
    worst_kw = {"WORST RECORD", "TIED WORST RECORD"}

    def _cols(df):
        cols = ["Category", "Team", "Value"]
        if "Status" in df.columns:
            cols.append("Status")
        return df[cols].copy()

    tdf, wdf = _cols(top), _cols(worst)
    tr, wr = len(tdf), len(wdf)

    recap_w = 12.5 if carousel_matchup is not None else 11.0
    fig, axs = plt.subplots(
        2,
        1,
        figsize=(recap_w, 0.62 * (max(tr, wr) + 2)),
        dpi=220,
        gridspec_kw={"height_ratios": [tr + 2, wr + 2]},
    )
    fig.patch.set_facecolor(bg)
    title = (
        f"{LEAGUE_NAME} Weekly Recap — Matchup {carousel_matchup}"
        if carousel_matchup is not None
        else f"{LEAGUE_NAME} Weekly Recap – Week {week}"
    )
    fig.suptitle(
        title,
        fontsize=22,
        color=tc,
        weight="bold",
        y=0.99,
    )
    if carousel_matchup is None:
        fig.text(
            0.5,
            0.945,
            f"Created by @{BRAND_NAME} · Data: ESPN",
            ha="center",
            va="top",
            fontsize=11,
            color=COLORS["footer_fg"],
        )

    def _draw(ax, df, title, hdr_color):
        ax.axis("off")
        from matplotlib.patches import FancyBboxPatch

        panel = FancyBboxPatch(
            (0.01, 0.01),
            0.98,
            0.98,
            boxstyle="round,pad=0.015,rounding_size=0.02",
            facecolor="#FFFFFF",
            edgecolor="#D7D2C8",
            linewidth=1.0,
            transform=ax.transAxes,
            zorder=0,
        )
        ax.add_patch(panel)
        table = Table(ax, bbox=[0.02, 0.02, 0.96, 0.96])
        nc = len(df.columns)

        for j in range(nc):
            c = table.add_cell(0, j, 1 / nc, 0.21, text=title if j == 0 else "",
                               loc="center", facecolor=hdr_color)
            if j == 0:
                c.get_text().set_fontsize(15)
                c.get_text().set_weight("bold")
                c.get_text().set_color(tc)

        hdr_row = "#EEF2E8"
        for j, col in enumerate(df.columns):
            c = table.add_cell(1, j, 1 / nc, 0.16, text=col, loc="center", facecolor=hdr_row)
            c.get_text().set_fontsize(11)
            c.get_text().set_weight("bold")
            c.get_text().set_color(tc)

        for ri, (_, row) in enumerate(df.iterrows()):
            status = str(row.get("Status", "")).strip()
            zebra = "#F8F8F6" if ri % 2 == 0 else "#FFFFFF"
            rbg = "#CBD3A0" if status in record_kw else "#FFB188" if status in worst_kw else zebra
            for j, col in enumerate(df.columns):
                val = row[col]
                if col == "Value":
                    fmt = f"{float(val):.3f}" if row["Category"] in FLOAT_CATS else f"{int(float(val))}"
                else:
                    fmt = str(val)
                c = table.add_cell(ri + 2, j, 1 / nc, 0.14, text=fmt, loc="center", facecolor=rbg)
                c.get_text().set_fontsize(10 if carousel_matchup is None else 11)
                c.get_text().set_color(tc)
        _soften_table_edges(table)
        ax.add_table(table)

    _draw(axs[0], tdf, "Top Performers", COLORS["accent"])
    _draw(axs[1], wdf, "Worst Performers", COLORS["highlight"])

    bottom_pad = 0.10 if carousel_matchup is not None else 0.06
    plt.subplots_adjust(left=0.06, right=0.94, top=0.88, bottom=bottom_pad, hspace=0.28)
    if carousel_matchup is not None and carousel_slide:
        draw_carousel_footer(fig, matchup=carousel_matchup, slide=carousel_slide)
    WEEKLY_TABLE_IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    out = WEEKLY_TABLE_IMAGES_DIR / f"week_{week:02d}_recap.png"
    fig.savefig(out, bbox_inches="tight", facecolor=bg, dpi=200)
    plt.close(fig)
    log.info("Recap image saved: %s", out)


# ── public entry point ───────────────────────────────────────────────────

def main(
    week: int | None = None,
    *,
    carousel_matchup: int | None = None,
    carousel_slide: str | None = None,
) -> None:
    if week is None:
        week = _latest_week()
    if not week:
        log.error("No valid weekly stats found")
        return

    latest_df = _load_week(week)
    history = _load_history(week)

    use_status = not history.empty
    top, worst = analyze_weekly_records(latest_df, history, return_status=use_status)

    RECORDS_DIR.mkdir(parents=True, exist_ok=True)
    top.to_csv(RECORDS_DIR / f"week_{week:02d}_top.csv", index=False)
    worst.to_csv(RECORDS_DIR / f"week_{week:02d}_worst.csv", index=False)
    _save_markdown(week, top, worst)
    _render_image(
        top,
        worst,
        week,
        carousel_matchup=carousel_matchup,
        carousel_slide=carousel_slide,
    )
