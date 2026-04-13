"""
Ordered matchup-period image carousel: results, standings, Monday visuals, MVP.
"""

from __future__ import annotations

import matplotlib

matplotlib.use("Agg")

import math
import shutil
from io import BytesIO
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import requests
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from matplotlib.patches import FancyBboxPatch, Rectangle
from matplotlib.table import Table

from fantasyxii.config import (
    AVG_CATEGORIES,
    BATTER_H2H_CATEGORIES,
    BRAND_NAME,
    CATEGORY_DIRECTION,
    COLORS,
    LEAGUE_NAME,
    OUTPUT_DIR,
    PITCHER_H2H_CATEGORIES,
    VALID_CATEGORIES,
    WEEKLY_BARPLOTS_DIR,
    WEEKLY_TABLE_IMAGES_DIR,
    setup_logging,
)
from fantasyxii.stats.matchup_mvp import mlb_headshot_url
from fantasyxii.viz.carousel_footer import draw_carousel_footer

log = setup_logging("matchup_carousel")

# Head-to-head card styling (MalliHub-inspired)
_CARD_BG = "#FFFFFF"
_CARD_EDGE = "#D7D2C8"
_WIN_CELL = "#C8E6C9"
_WIN_TEXT = "#1B3D2F"
_TIE_CELL = "#FFF9C4"
_HEADER_SUB = "#5C6B73"
_FLOAT_CATS = set(AVG_CATEGORIES)

# Playoff line (top N regular-season spots) for standings highlighting.
_PLAYOFF_LINE = 7

_TABLE_EDGE = "#D0CCC4"
_TABLE_EDGE_W = 0.45

# Dark page + light stat panel; accents from Mallitalytics COLORS (bar green, highlight orange).
_R01_BG = "#1c262b"
_R01_HEADER = COLORS["text"]
_R01_SCORE_FILL = COLORS["highlight"]
_R01_SCORE_EDGE = "#d96516"
_R01_WIN = COLORS["bar"]
_R01_TABLE_HEADER = "#e8ede4"
_R01_ROW_A = "#f8fafc"
_R01_ROW_B = "#f2f7f0"
_R01_TEXT = COLORS["text"]
_R01_TEXT_MUTED = COLORS["footer_fg"]
_R01_PANEL_EDGE = COLORS["grid"]
_R01_FOOTER_BAR = COLORS["bar"]
_R01_ACCENT_DOT = COLORS["highlight"]


def draw_results_dark_footer(
    fig: plt.Figure,
    *,
    matchup: int,
    right_label: str,
) -> None:
    """Footer bar using brand green; white text for contrast on dark carousel."""
    bar_h = 0.052
    fig.patches.append(
        Rectangle(
            (0, 0),
            1,
            bar_h,
            transform=fig.transFigure,
            facecolor=_R01_FOOTER_BAR,
            edgecolor="none",
            zorder=50,
            clip_on=False,
        )
    )
    yc = bar_h / 2
    fig.text(
        0.04,
        yc,
        f"@{BRAND_NAME}",
        transform=fig.transFigure,
        ha="left",
        va="center",
        fontsize=12,
        color="white",
        weight="bold",
        zorder=51,
    )
    fig.text(
        0.5,
        yc,
        f"Matchup {matchup} · {LEAGUE_NAME}",
        transform=fig.transFigure,
        ha="center",
        va="center",
        fontsize=12,
        color="white",
        weight="bold",
        zorder=51,
    )
    fig.text(
        0.96,
        yc,
        right_label,
        transform=fig.transFigure,
        ha="right",
        va="center",
        fontsize=12,
        color="white",
        family="monospace",
        zorder=51,
    )


def _soften_table_edges(table: Table) -> None:
    for cell in table.get_celld().values():
        cell.set_edgecolor(_TABLE_EDGE)
        cell.set_linewidth(_TABLE_EDGE_W)


def _parse_numeric_cat(cat: str, raw) -> float | None:
    if raw is None or raw == "-" or raw == "":
        return None
    if isinstance(raw, str) and raw.strip() == "∞":
        return float("inf")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _category_winner_side(
    hv: float | None,
    av: float | None,
    cat: str,
) -> str | None:
    """Return 'away', 'home', 'tie', or None if not comparable."""
    if hv is None or av is None:
        return None
    from math import isinf, isnan

    if isnan(hv) or isnan(av):
        return None
    hi = isinf(hv)
    ai = isinf(av)
    if hi and ai:
        return "tie"
    if hi:
        return "home" if CATEGORY_DIRECTION.get(cat, True) else "away"
    if ai:
        return "away" if CATEGORY_DIRECTION.get(cat, True) else "home"
    higher = CATEGORY_DIRECTION.get(cat, True)
    if hv == av:
        return "tie"
    if higher:
        if hv > av:
            return "away"
        if av > hv:
            return "home"
    else:
        if hv < av:
            return "away"
        if av < hv:
            return "home"
    return "tie"


def _fmt_cat_cell(cat: str, raw) -> str:
    v = _parse_numeric_cat(cat, raw)
    if v is None:
        return "—"
    from math import isinf, isnan

    if isnan(v):
        return "—"
    if isinf(v):
        return "∞"
    if cat in _FLOAT_CATS:
        return f"{v:.3f}"
    return f"{int(round(v))}"


def _draw_category_table(
    ax,
    cats: dict[str, Any],
    away: str,
    home: str,
    category_list: list[str],
    *,
    section_title: str,
    title_color: str,
) -> None:
    """Compact H2H table for one stat block (batting or pitching)."""
    ax.set_axis_off()
    tc = COLORS["text"]
    ax.text(
        0.5,
        0.97,
        section_title,
        transform=ax.transAxes,
        ha="center",
        va="top",
        fontsize=11,
        weight="bold",
        color=title_color,
    )
    nc = 1 + len(category_list)
    table = Table(ax, bbox=[0.02, 0.02, 0.96, 0.88])
    hdr = "#E8EDE4"
    for j in range(nc):
        txt = "" if j == 0 else category_list[j - 1]
        c = table.add_cell(0, j, 1 / nc, 0.14, text=txt, loc="center", facecolor=hdr)
        c.get_text().set_fontsize(10)
        c.get_text().set_weight("bold")
        c.get_text().set_color(tc)

    for row_idx, (team_abbr, side_key) in enumerate([(away, "away"), (home, "home")], start=1):
        c0 = table.add_cell(row_idx, 0, 1 / nc, 0.18, text=team_abbr, loc="center", facecolor="#FAFAFA")
        c0.get_text().set_weight("bold")
        c0.get_text().set_fontsize(11)
        c0.get_text().set_color(tc)
        for j, cat in enumerate(category_list, start=1):
            cell = cats.get(cat) or {}
            hv = _parse_numeric_cat(cat, cell.get("away"))
            av = _parse_numeric_cat(cat, cell.get("home"))
            win = _category_winner_side(hv, av, cat)
            raw = cell.get(side_key)
            disp = _fmt_cat_cell(cat, raw)
            bg_cell = "white"
            fg = tc
            if win == "away" and side_key == "away":
                bg_cell = _WIN_CELL
                fg = _WIN_TEXT
            elif win == "home" and side_key == "home":
                bg_cell = _WIN_CELL
                fg = _WIN_TEXT
            elif win == "tie":
                bg_cell = _TIE_CELL
            ce = table.add_cell(row_idx, j, 1 / nc, 0.18, text=disp, loc="center", facecolor=bg_cell)
            ce.get_text().set_fontsize(10)
            ce.get_text().set_color(fg)

    _soften_table_edges(table)
    ax.add_table(table)


def matchup_output_dir(matchup: int) -> Path:
    return OUTPUT_DIR / f"matchup_{matchup}"


def _render_one_dark_matchup_card(ax, m: dict[str, Any]) -> None:
    """
    Single H2H card: dark header, brand-orange score pill, 14-column stat grid.

    The stat table must sit *above* the light panel in z-order — a full-card white
    patch was previously drawn on top of the table, which hid all cell text.
    """
    ax.set_facecolor(_R01_BG)
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")

    if not m.get("away_team"):
        ax.text(0.5, 0.5, "No matchup data", ha="center", va="center", color="white", fontsize=11)
        return

    away = m.get("away_team", "")
    home = m.get("home_team", "")
    score = str(m.get("score", ""))
    res = m.get("result", "")
    cats = m.get("categories") or {}

    # Light panel: **only** the table zone (does not cover the header band).
    table_top_y = 0.535
    panel = FancyBboxPatch(
        (0.025, 0.028),
        0.95,
        table_top_y - 0.028,
        boxstyle="round,pad=0.006,rounding_size=0.014",
        facecolor="#ffffff",
        edgecolor=_R01_PANEL_EDGE,
        linewidth=1.0,
        transform=ax.transAxes,
        zorder=1,
    )
    ax.add_patch(panel)

    header = Rectangle(
        (0.025, table_top_y),
        0.95,
        0.97 - table_top_y,
        facecolor=_R01_HEADER,
        edgecolor="none",
        transform=ax.transAxes,
        zorder=2,
    )
    ax.add_patch(header)

    pill_w, pill_h = 0.22, 0.12
    cy_header = table_top_y + (0.97 - table_top_y) * 0.52
    pill = FancyBboxPatch(
        (0.5 - pill_w / 2, cy_header - pill_h / 2),
        pill_w,
        pill_h,
        boxstyle="round,pad=0.012,rounding_size=0.05",
        facecolor=_R01_SCORE_FILL,
        edgecolor=_R01_SCORE_EDGE,
        linewidth=1.8,
        transform=ax.transAxes,
        zorder=3,
    )
    ax.add_patch(pill)
    ax.text(
        0.5,
        cy_header,
        score,
        ha="center",
        va="center",
        fontsize=12,
        weight="bold",
        color="white",
        transform=ax.transAxes,
        zorder=4,
    )

    away_won = res == "Away"
    home_won = res == "Home"
    tie = res == "Tie"
    ty = table_top_y + (0.97 - table_top_y) * 0.78

    ax.text(
        0.06,
        ty,
        away,
        ha="left",
        va="center",
        fontsize=11,
        weight="bold",
        color="white",
        transform=ax.transAxes,
        zorder=4,
    )
    if away_won and not tie:
        ax.text(
            min(0.06 + len(str(away)) * 0.028, 0.38),
            ty,
            "◆",
            ha="left",
            va="center",
            fontsize=11,
            color=_R01_WIN,
            transform=ax.transAxes,
            zorder=4,
        )

    ax.text(
        0.94,
        ty,
        home,
        ha="right",
        va="center",
        fontsize=11,
        weight="bold",
        color="white",
        transform=ax.transAxes,
        zorder=4,
    )
    if home_won and not tie:
        ax.text(
            max(0.94 - len(str(home)) * 0.028 - 0.03, 0.55),
            ty,
            "◆",
            ha="right",
            va="center",
            fontsize=11,
            color=_R01_WIN,
            transform=ax.transAxes,
            zorder=4,
        )

    nc = 1 + len(VALID_CATEGORIES)
    table = Table(ax, bbox=[0.035, 0.042, 0.93, table_top_y - 0.055])
    edge = COLORS["grid"]

    for j in range(nc):
        txt = "Team" if j == 0 else VALID_CATEGORIES[j - 1]
        c = table.add_cell(0, j, 1 / nc, 0.18, text=txt, loc="center", facecolor=_R01_TABLE_HEADER)
        c.get_text().set_fontsize(8)
        c.get_text().set_weight("bold")
        c.get_text().set_color(_R01_TEXT)
        c.set_edgecolor(edge)
        c.set_linewidth(0.4)

    for row_idx, (abbr, side_key) in enumerate([(away, "away"), (home, "home")], start=1):
        row_bg = _R01_ROW_A if row_idx == 1 else _R01_ROW_B
        c0 = table.add_cell(row_idx, 0, 1 / nc, 0.22, text=abbr, loc="center", facecolor=row_bg)
        c0.get_text().set_weight("bold")
        c0.get_text().set_fontsize(9)
        c0.get_text().set_color(_R01_TEXT)
        c0.set_edgecolor(edge)
        c0.set_linewidth(0.4)

        for j, cat in enumerate(VALID_CATEGORIES, start=1):
            cell = cats.get(cat) or {}
            hv = _parse_numeric_cat(cat, cell.get("away"))
            av = _parse_numeric_cat(cat, cell.get("home"))
            win = _category_winner_side(hv, av, cat)
            raw = cell.get(side_key)
            disp = _fmt_cat_cell(cat, raw)

            is_win = (win == "away" and side_key == "away") or (win == "home" and side_key == "home")
            if win == "tie":
                fg = _R01_TEXT
                wt = "normal"
            elif is_win:
                fg = _R01_WIN
                wt = "bold"
            else:
                fg = _R01_TEXT_MUTED
                wt = "normal"

            ce = table.add_cell(row_idx, j, 1 / nc, 0.22, text=disp, loc="center", facecolor=row_bg)
            ce.get_text().set_fontsize(9)
            ce.get_text().set_color(fg)
            ce.get_text().set_weight(wt)
            ce.set_edgecolor(edge)
            ce.set_linewidth(0.4)

    ax.add_table(table)
    table.set_zorder(25)
    for cell in table.get_celld().values():
        cell.set_zorder(25)


def render_matchup_results(
    web_data: dict[str, Any],
    matchup: int,
    out_path: Path,
    *,
    team_logos: dict[str, Any] | None = None,
    slide: str = "01",
    carousel_slide_fraction: tuple[int, int] | None = None,
) -> None:
    """
    Dark-card matchup results (single 14-column grid per game), 2-column layout for many H2Hs.

    ``carousel_slide_fraction`` e.g. ``(1, 6)`` renders footer as ``1/6``; if omitted, uses ``slide``.
    ``team_logos`` is ignored for this layout (reference design is text-first).
    """
    del team_logos  # text-first dark cards; keep API for callers
    rows = [m for m in web_data.get("matchups", []) if m.get("week") == matchup]
    rows = sorted(rows, key=lambda x: (x.get("away_team", ""), x.get("home_team", "")))

    match_rows = rows if rows else [{}]
    n = len(match_rows)
    ncols = 2 if n > 1 else 1
    nrows = int(math.ceil(n / ncols))
    fig_w = 11.0 if ncols == 1 else 21.0
    fig_h = 5.2 + 5.0 * nrows
    fig = plt.figure(figsize=(fig_w, fig_h), dpi=240)
    fig.patch.set_facecolor(_R01_BG)

    title_y = 0.97
    fig.text(
        0.5,
        title_y,
        f"Matchup {matchup} — Results",
        ha="center",
        va="top",
        fontsize=21,
        weight="bold",
        color="white",
    )
    fig.text(0.36, title_y, "●", ha="center", va="top", fontsize=11, color=_R01_ACCENT_DOT)
    fig.text(0.64, title_y, "●", ha="center", va="top", fontsize=11, color=_R01_ACCENT_DOT)

    outer = fig.add_gridspec(
        nrows,
        ncols,
        height_ratios=[1.0] * nrows,
        width_ratios=[1.0] * ncols,
        hspace=0.30,
        wspace=0.14,
        top=0.88,
        bottom=0.085,
        left=0.035,
        right=0.965,
    )

    for i, m in enumerate(match_rows):
        r, c = divmod(i, ncols)
        ax = fig.add_subplot(outer[r, c])
        _render_one_dark_matchup_card(ax, m)

    right_footer = (
        f"{carousel_slide_fraction[0]}/{carousel_slide_fraction[1]}"
        if carousel_slide_fraction
        else slide
    )
    draw_results_dark_footer(fig, matchup=matchup, right_label=right_footer)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", facecolor=_R01_BG)
    plt.close(fig)
    log.info("Wrote %s", out_path)


def _download_headshot(mlb_id: str, size: tuple[int, int] = (90, 90)):
    url = mlb_headshot_url(mlb_id)
    try:
        r = requests.get(url, timeout=25)
        r.raise_for_status()
        from PIL import Image

        im = Image.open(BytesIO(r.content)).convert("RGBA")
        resample = getattr(Image, "Resampling", Image).LANCZOS
        im = im.resize(size, resample)
        return np.asarray(im)
    except Exception as e:
        log.warning("Headshot fetch failed for %s: %s", mlb_id, e)
        return None


def render_standings(
    web_data: dict[str, Any],
    out_path: Path,
    *,
    matchup: int,
    slide: str = "02",
) -> None:
    from matplotlib.patches import FancyBboxPatch

    st = web_data.get("standings", [])
    bg, tc = COLORS["background"], COLORS["text"]
    fig, ax = plt.subplots(figsize=(11, max(6.5, 0.48 * len(st) + 3.2)), dpi=220)
    fig.patch.set_facecolor(bg)
    ax.axis("off")
    fig.suptitle(f"{LEAGUE_NAME} — Standings", fontsize=22, color=tc, weight="bold", y=0.96)
    fig.text(
        0.5,
        0.915,
        f"Gold = 1st · Green = playoff line (top {_PLAYOFF_LINE})",
        ha="center",
        va="top",
        fontsize=10,
        color=COLORS["footer_fg"],
    )
    panel = FancyBboxPatch(
        (0.05, 0.10),
        0.90,
        0.78,
        boxstyle="round,pad=0.012,rounding_size=0.018",
        facecolor="#FFFFFF",
        edgecolor=_CARD_EDGE,
        linewidth=1.0,
        transform=ax.transAxes,
        zorder=0,
    )
    ax.add_patch(panel)
    headers = ["Rank", "Team", "W", "L", "T"]
    data: list[tuple[list[str], int | None]] = []
    for s in sorted(st, key=lambda x: x.get("rank", 99)):
        rk = s.get("rank")
        try:
            rki = int(float(rk)) if rk is not None and str(rk).strip() != "" else None
        except (TypeError, ValueError):
            rki = None
        data.append(
            (
                [
                    str(s.get("rank", "")),
                    str(s.get("team", "")),
                    str(s.get("wins", "")),
                    str(s.get("losses", "")),
                    str(s.get("ties", "")),
                ],
                rki,
            )
        )
    if not data:
        data = [(["—", "—", "—", "—", "—"], None)]
    nc = len(headers)
    table = Table(ax, bbox=[0.07, 0.11, 0.86, 0.76])
    hdr_bg = COLORS["highlight"]
    for j, h in enumerate(headers):
        c = table.add_cell(0, j, 1 / nc, 0.07, text=h, loc="center", facecolor=hdr_bg)
        c.get_text().set_color(COLORS["header_fg"])
        c.get_text().set_weight("bold")
        c.get_text().set_fontsize(11)
    _first = "#FFF4D6"
    _playoff = "#E3F2E4"
    _out = "#FFFFFF"
    _out_alt = "#F5F5F3"
    for i, (row, rki) in enumerate(data):
        if rki == 1:
            rbg = _first
        elif rki is not None and 2 <= rki <= _PLAYOFF_LINE:
            rbg = _playoff
        else:
            rbg = _out if i % 2 == 0 else _out_alt
        for j, val in enumerate(row):
            c = table.add_cell(i + 1, j, 1 / nc, 0.052, text=str(val), loc="center", facecolor=rbg)
            c.get_text().set_color(tc)
            c.get_text().set_fontsize(11)
            if j == 0 and rki == 1:
                c.get_text().set_weight("bold")
                c.get_text().set_fontsize(12)
    _soften_table_edges(table)
    ax.add_table(table)
    draw_carousel_footer(fig, matchup=matchup, slide=slide)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", facecolor=bg)
    plt.close(fig)
    log.info("Wrote %s", out_path)


def _draw_mvp_player_row(fig: plt.Figure, y: float, player: dict[str, Any], row_bg: str) -> None:
    tc = COLORS["text"]
    rect = Rectangle(
        (0.04, y - 0.038),
        0.92,
        0.076,
        facecolor=row_bg,
        edgecolor=tc,
        linewidth=1,
        transform=fig.transFigure,
    )
    fig.patches.append(rect)
    photo = _download_headshot(player["mlb_id"], size=(64, 64))
    if photo is not None:
        imagebox = OffsetImage(photo, zoom=0.42)
        ab = AnnotationBbox(
            imagebox,
            (0.09, y),
            frameon=False,
            xycoords="figure fraction",
            box_alignment=(0.5, 0.5),
        )
        fig.add_artist(ab)
    rk = player.get("rank", 0)
    fig.text(0.045, y, str(rk), ha="center", va="center", fontsize=12, weight="bold", color=tc)
    fig.text(
        0.16,
        y + 0.018,
        player.get("player_name", ""),
        ha="left",
        va="center",
        fontsize=11,
        weight="bold",
        color=tc,
    )
    sub = f"{player.get('fantasy_team_abbrev', '')} · {player.get('team', '')}"
    fig.text(0.16, y - 0.02, sub, ha="left", va="center", fontsize=8, style="italic", color=COLORS["footer_fg"])
    fig.text(
        0.42,
        y,
        f"Score {player.get('PerformanceScore', 0):.2f}",
        ha="center",
        va="center",
        fontsize=10,
        weight="bold",
        color=tc,
    )
    stats = player.get("display_stats", [])
    base_x = 0.52
    for j, (lab, val) in enumerate(stats[:7]):
        x_pos = base_x + j * 0.065
        fig.text(
            x_pos,
            y + 0.02,
            val,
            ha="center",
            va="center",
            fontsize=9,
            weight="bold",
            color=tc,
            family="monospace",
        )
        fig.text(x_pos, y - 0.022, lab, ha="center", va="center", fontsize=7, color=tc)


def render_mvp_top3_bat_pitch(
    batters: list[dict[str, Any]],
    pitchers: list[dict[str, Any]],
    matchup: int,
    out_path: Path,
    *,
    slide: str = "06",
) -> None:
    """Top 3 batting and top 3 pitching rows with headshots (FantasyXI-style rows)."""
    bg = COLORS["background"]
    tc = COLORS["text"]
    fig = plt.figure(figsize=(14, 8.9), dpi=220)
    fig.patch.set_facecolor(bg)
    fig.suptitle(
        f"Matchup {matchup} — Top 3 Batting & Pitching",
        fontsize=17,
        weight="bold",
        color=tc,
        y=0.96,
    )
    fig.text(
        0.5,
        0.915,
        f"{LEAGUE_NAME} · daily stats + MLB headshots",
        ha="center",
        va="top",
        fontsize=10,
        color=COLORS["footer_fg"],
    )

    row_bg = ["#FFE082", "#E8E8E8", "#DDC4A8"]
    row_step = 0.082

    y = 0.86
    fig.text(0.08, y, "Batting", fontsize=12, weight="bold", color=COLORS["bar"], transform=fig.transFigure)
    y -= 0.048
    if batters:
        for i, p in enumerate(batters[:3]):
            _draw_mvp_player_row(fig, y, p, row_bg[i] if i < 3 else "#FFFFFF")
            y -= row_step
    else:
        fig.text(
            0.5,
            y - 0.015,
            "No qualified batters (min 12 PA) for this window.",
            ha="center",
            fontsize=10,
            color=COLORS["footer_fg"],
        )
        y -= 0.065

    y -= 0.012
    fig.text(0.08, y, "Pitching", fontsize=12, weight="bold", color=COLORS["highlight"], transform=fig.transFigure)
    y -= 0.048
    if pitchers:
        for i, p in enumerate(pitchers[:3]):
            _draw_mvp_player_row(fig, y, p, row_bg[i] if i < 3 else "#FFFFFF")
            y -= row_step
    else:
        fig.text(
            0.5,
            y - 0.015,
            "No qualified pitchers (~4 IP min) for this window.",
            ha="center",
            fontsize=10,
            color=COLORS["footer_fg"],
        )
        y -= 0.065

    draw_carousel_footer(fig, matchup=matchup, slide=slide)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    plt.savefig(out_path, bbox_inches="tight", facecolor=bg)
    plt.close()
    log.info("Wrote %s", out_path)


def render_mvp_placeholder(
    matchup: int,
    out_path: Path,
    message: str,
    *,
    slide: str = "06",
) -> None:
    fig, ax = plt.subplots(figsize=(14, 5), dpi=200)
    fig.patch.set_facecolor(COLORS["background"])
    ax.axis("off")
    ax.text(
        0.5,
        0.55,
        f"Matchup {matchup} — MVP\n{message}",
        ha="center",
        va="center",
        fontsize=13,
        color=COLORS["text"],
    )
    draw_carousel_footer(fig, matchup=matchup, slide=slide)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", facecolor=COLORS["background"])
    plt.close(fig)


def paths_for_monday_visuals(week: int) -> dict[str, Path]:
    return {
        "recap": WEEKLY_TABLE_IMAGES_DIR / f"week_{week:02d}_recap.png",
        "team_summary": WEEKLY_TABLE_IMAGES_DIR / "team_summary_cumulative.png",
        "barplots": WEEKLY_BARPLOTS_DIR / f"week_{week:02}.png",
    }


def copy_if_exists(src: Path, dest: Path) -> bool:
    if not src.is_file():
        log.warning("Missing source file: %s", src)
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    log.info("Copied %s -> %s", src, dest)
    return True


def ensure_monday_visuals(week: int) -> dict[str, Path]:
    """Return paths to recap, team_summary, barplots (generate if missing)."""
    p = paths_for_monday_visuals(week)
    if not p["recap"].is_file():
        from fantasyxii.stats.weekly_report import main as report_main

        report_main(week=week)
    if not p["team_summary"].is_file():
        from fantasyxii.viz.team_summary import main as summary_main

        summary_main(week=week)
    if not p["barplots"].is_file():
        from fantasyxii.viz.weekly_bars import main as bars_main

        bars_main(week=week)
    return p


def prepare_monday_visuals_for_carousel(matchup: int) -> dict[str, Path]:
    """
    Regenerate recap + barplots with carousel footer; team summary only if missing
    (preserve Styler look; do not force regen).
    """
    from fantasyxii.stats.weekly_report import main as report_main
    from fantasyxii.viz.team_summary import main as summary_main
    from fantasyxii.viz.weekly_bars import main as bars_main

    p = paths_for_monday_visuals(matchup)
    report_main(week=matchup, carousel_matchup=matchup, carousel_slide="03")
    if not p["team_summary"].is_file():
        summary_main(week=matchup)
    bars_main(week=matchup, carousel_matchup=matchup, carousel_slide="05")
    return p


def build_carousel_images(
    *,
    matchup: int,
    web_data: dict[str, Any],
    bat_top3: list[dict[str, Any]] | None,
    pit_top3: list[dict[str, Any]] | None,
    out_dir: Path | None = None,
    mvp_skip_aggregate: bool = False,
    mvp_daily_loaded: bool = False,
) -> list[Path]:
    """
    Write 01–06 images into out_dir (default outputs/matchup_{matchup}/).
    """
    out = out_dir or matchup_output_dir(matchup)
    out.mkdir(parents=True, exist_ok=True)

    team_logos: dict[str, Any] = {}
    try:
        from fantasyxii.helpers.espn_team_logos import load_team_logo_arrays_by_abbrev

        team_logos = load_team_logo_arrays_by_abbrev(size=(44, 44))
    except Exception as e:
        log.debug("Team logos unavailable: %s", e)

    render_matchup_results(
        web_data,
        matchup,
        out / "01_results.png",
        team_logos=team_logos or None,
        slide="01",
        carousel_slide_fraction=(1, 6),
    )
    render_standings(web_data, out / "02_standings.png", matchup=matchup, slide="02")

    vis = prepare_monday_visuals_for_carousel(matchup)
    copy_if_exists(vis["recap"], out / "03_recap.png")
    copy_if_exists(vis["team_summary"], out / "04_team_summary.png")
    copy_if_exists(vis["barplots"], out / "05_barplots.png")

    if mvp_skip_aggregate:
        render_mvp_placeholder(
            matchup,
            out / "06_mvp.png",
            "MVP skipped (--skip-mvp).\nRe-run carousel without that flag.",
            slide="06",
        )
    elif not mvp_daily_loaded:
        render_mvp_placeholder(
            matchup,
            out / "06_mvp.png",
            "No daily batting/pitching CSVs for this matchup window.\n"
            "Sync Drive (rclone) or run daily extract so both batting_YYYY-MM-DD.csv "
            "and pitching_YYYY-MM-DD.csv exist for each day.",
            slide="06",
        )
    else:
        render_mvp_top3_bat_pitch(
            bat_top3 or [],
            pit_top3 or [],
            matchup,
            out / "06_mvp.png",
            slide="06",
        )

    return [
        out / "01_results.png",
        out / "02_standings.png",
        out / "03_recap.png",
        out / "04_team_summary.png",
        out / "05_barplots.png",
        out / "06_mvp.png",
    ]
