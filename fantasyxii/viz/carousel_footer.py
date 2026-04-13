"""
Shared footer for WhatsApp matchup carousel slides (matplotlib figures).

Layout: brand left, "Matchup N · {league}" center, slide code right.
"""

from __future__ import annotations

import matplotlib.pyplot as plt

from fantasyxii.config import BRAND_NAME, COLORS, LEAGUE_NAME


def draw_carousel_footer(
    fig: plt.Figure,
    *,
    matchup: int,
    slide: str,
    y: float = 0.028,
    fontsize: int = 12,
    brand_color: str | None = None,
    center_color: str | None = None,
    slide_color: str | None = None,
) -> None:
    """Draw standardized bottom footer in figure coordinates (WhatsApp-readable)."""
    fg = brand_color or COLORS["footer_fg"]
    tc = center_color or COLORS["text"]
    sg = slide_color or COLORS["footer_fg"]
    fig.text(
        0.04,
        y,
        f"@{BRAND_NAME}",
        ha="left",
        va="bottom",
        fontsize=fontsize,
        color=fg,
        weight="bold",
    )
    fig.text(
        0.5,
        y,
        f"Matchup {matchup} · {LEAGUE_NAME}",
        ha="center",
        va="bottom",
        fontsize=fontsize,
        color=tc,
        weight="bold",
    )
    fig.text(
        0.96,
        y,
        str(slide),
        ha="right",
        va="bottom",
        fontsize=fontsize,
        color=sg,
        family="monospace",
    )
