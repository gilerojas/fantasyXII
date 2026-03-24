"""
FantasyXII – Mallitalytics Branding & Table Export

Consistent styling for all table images. Uses matplotlib.table so output
works headless (GitHub Actions, servers without a display).
"""

import os

import matplotlib as mpl
import matplotlib.pyplot as plt
from matplotlib.table import Table
from pandas.io.formats.style import Styler

from fantasyxii.config import COLORS, LEAGUE_NAME, BRAND_NAME

mpl.rcParams["font.family"] = "DejaVu Sans"


def apply_table_styling(
    styler: Styler,
    *,
    title: str = "Team Summary",
    latest_week: int | None = None,
    data_source: str = "espn_api",
) -> Styler:
    """Apply Mallitalytics CSS styling to a pandas Styler (for dfi export)."""
    suffix = f" (Week {latest_week})" if latest_week is not None else ""
    caption = f"{LEAGUE_NAME} – {title}{suffix}".strip(" –")
    footer = f"Created by @{BRAND_NAME} · Source: {data_source}"

    styler.set_table_styles([
        {"selector": "thead th", "props": [
            ("background-color", COLORS["background"]),
            ("color", COLORS["text"]), ("font-weight", "bold")]},
        {"selector": "caption", "props": [
            ("color", COLORS["text"]), ("font-size", "16px"), ("font-weight", "bold")]},
        {"selector": "tbody td", "props": [("color", COLORS["text"])]},
        {"selector": "th", "props": [
            ("background-color", COLORS["background"]), ("color", COLORS["text"])]},
    ])
    styler.set_table_attributes('style="border-collapse:collapse; margin-bottom:20px"')
    styler.set_caption(
        caption + "<br><span style='font-size:12px; color:gray;'>" + footer + "</span>"
    )
    return styler


def export_highlight_tables_as_image(batters_df, pitchers_df, freeze_date, output_path):
    """Export top-batters and top-pitchers DataFrames as a single branded PNG."""
    bg = COLORS["background"]
    tc = COLORS["text"]

    def _draw(ax, df, hdr_bg, caption):
        ax.axis("off")
        nc = len(df.columns)
        fixed = {"player_name": 0.10, "team_abbrev": 0.06}
        other = [c for c in df.columns if c not in fixed]
        rem = 1.0 - sum(fixed.values())
        ow = rem / len(other) if other else 0
        widths = [fixed.get(c, ow) for c in df.columns]

        table = Table(ax, bbox=[0, 0, 1, 1])
        ax.text(0.5, 1.07, caption, ha="center", va="bottom",
                fontsize=14, color=hdr_bg, fontweight="bold", transform=ax.transAxes)

        for j, col in enumerate(df.columns):
            c = table.add_cell(0, j, widths[j], 0.13, text=col, loc="center",
                               facecolor=hdr_bg, edgecolor=COLORS["grid"])
            c.get_text().set_fontsize(12)
            c.get_text().set_weight("bold")
            c.get_text().set_color(COLORS["header_fg"])

        for i, row in df.reset_index(drop=True).iterrows():
            rbg = "white" if i % 2 == 0 else "#f6f6f6"
            for j, col in enumerate(df.columns):
                c = table.add_cell(i + 1, j, widths[j], 0.11, text=str(row[col]),
                                   loc="center", facecolor=rbg, edgecolor=COLORS["grid"])
                c.get_text().set_fontsize(11)
                c.get_text().set_color(tc)

        table.auto_set_font_size(False)
        table.auto_set_column_width(list(range(nc)))
        ax.add_table(table)

    nb, np_ = len(batters_df), len(pitchers_df)
    fig, axs = plt.subplots(3, 1, figsize=(8, 6 + 0.15 * (nb + np_)), dpi=180,
                            gridspec_kw={"height_ratios": [1.2, nb + 2, np_ + 2]})
    fig.patch.set_facecolor(bg)

    axs[0].axis("off")
    axs[0].text(0.5, 0.75, f"{LEAGUE_NAME} Highlights – {freeze_date}",
                fontsize=16, color=tc, weight="bold", ha="center", va="top")
    axs[0].text(0.5, 0.10, f"Created by: @{BRAND_NAME}  |  Data Source: espn_api",
                fontsize=8, color=COLORS["footer_fg"], ha="center", va="top")

    _draw(axs[1], batters_df, COLORS["accent"], "Top Batters")
    _draw(axs[2], pitchers_df, COLORS["highlight"], "Top Pitchers")

    plt.subplots_adjust(left=0.05, right=0.95, top=0.88, bottom=0.07, hspace=0.35)
    os.makedirs(os.path.dirname(str(output_path)), exist_ok=True)
    fig.savefig(str(output_path), bbox_inches="tight", facecolor=bg)
    plt.close(fig)
