"""Shared theme system for the New_Viz_Test carousel prototype."""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle

from fantasyxii.config import BRAND_NAME, COLORS, LEAGUE_NAME

SLIDE_WIDTH = 8.0
SLIDE_HEIGHT = 10.0
SLIDE_DPI = 200

BG = COLORS["background"]
TEXT = COLORS["text"]
ACCENT = COLORS["highlight"]
GREEN = COLORS["bar"]
SOFT = COLORS["accent"]
GRID = COLORS["grid"]
FOOT = COLORS["footer_fg"]

CONTENT_LEFT = 0.05
CONTENT_RIGHT = 0.95
CONTENT_BOTTOM = 0.08
CONTENT_TOP = 0.90


def new_figure() -> plt.Figure:
    """Create a standard light-theme carousel figure."""
    fig = plt.figure(figsize=(SLIDE_WIDTH, SLIDE_HEIGHT), dpi=SLIDE_DPI)
    fig.patch.set_facecolor(BG)
    return fig


def add_title(fig: plt.Figure, title: str, subtitle: str | None = None) -> None:
    """Top-of-slide title stack."""
    y_title = 0.965
    fig.text(0.5, y_title, title, ha="center", va="top", fontsize=20, weight="bold", color=TEXT)
    if subtitle:
        fig.text(0.5, 0.936, subtitle, ha="center", va="top", fontsize=10, color=FOOT)


def add_footer(fig: plt.Figure, *, matchup: int, slide_idx: int, slide_total: int) -> None:
    """Uniform footer used on every prototype slide."""
    y = 0.028
    fig.text(0.04, y, f"@{BRAND_NAME}", ha="left", va="bottom", fontsize=11, color=FOOT, weight="bold")
    fig.text(
        0.5,
        y,
        f"Matchup {matchup} · {LEAGUE_NAME}",
        ha="center",
        va="bottom",
        fontsize=11,
        color=TEXT,
        weight="bold",
    )
    fig.text(
        0.96,
        y,
        f"{slide_idx}/{slide_total}",
        ha="right",
        va="bottom",
        fontsize=11,
        color=FOOT,
        family="monospace",
    )


def add_card(ax, *, facecolor: str = "#FFFFFF", edgecolor: str = GRID, pad: float = 0.012) -> FancyBboxPatch:
    """Rounded card background aligned to the axes."""
    card = FancyBboxPatch(
        (0.0, 0.0),
        1.0,
        1.0,
        boxstyle=f"round,pad={pad},rounding_size=0.02",
        facecolor=facecolor,
        edgecolor=edgecolor,
        linewidth=1.0,
        transform=ax.transAxes,
        zorder=0,
    )
    ax.add_patch(card)
    return card


def add_section_header(ax, title: str, *, color: str) -> None:
    """Section title used inside cards and tables."""
    ax.text(0.02, 0.98, title, ha="left", va="top", fontsize=12, color=color, weight="bold", transform=ax.transAxes)


def add_footer_band(ax, *, color: str = SOFT, height: float = 0.01) -> None:
    """Tiny decorative brand line for cards."""
    ax.add_patch(Rectangle((0, 1 - height), 1, height, transform=ax.transAxes, facecolor=color, edgecolor="none"))
