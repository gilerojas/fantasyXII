"""New slide renderers for the clean-sheet carousel prototype."""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import requests
from matplotlib.colors import to_rgb
from matplotlib.offsetbox import AnnotationBbox, OffsetImage
from matplotlib.patches import FancyBboxPatch
from matplotlib.table import Table
from PIL import Image

from fantasyxii.config import AVG_CATEGORIES, BATTER_H2H_CATEGORIES, CATEGORY_DIRECTION, PITCHER_H2H_CATEGORIES, VALID_CATEGORIES
from fantasyxii.stats.matchup_mvp import mlb_headshot_url

from New_Viz_Test.theme import (
    ACCENT,
    BG,
    CONTENT_LEFT,
    CONTENT_RIGHT,
    FOOT,
    GREEN,
    GRID,
    TEXT,
    add_card,
    add_footer,
    add_section_header,
    add_title,
    new_figure,
)

LIGHT_GREEN = "#EAF4EE"
LIGHT_GOLD = "#FFF7E3"
ROW_ALT = "#FAFAF8"


def _parse_numeric_cat(cat: str, raw: Any) -> float | None:
    if raw in (None, "", "-"):
        return None
    if isinstance(raw, str) and raw.strip() == "∞":
        return float("inf")
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _winner_side(away_value: float | None, home_value: float | None, cat: str) -> str | None:
    if away_value is None or home_value is None:
        return None
    higher_is_better = CATEGORY_DIRECTION.get(cat, True)
    if away_value == home_value:
        return "tie"
    if higher_is_better:
        return "away" if away_value > home_value else "home"
    return "away" if away_value < home_value else "home"


def _fmt_cat_value(cat: str, raw: Any) -> str:
    val = _parse_numeric_cat(cat, raw)
    if val is None:
        return "—"
    if np.isinf(val):
        return "∞"
    if cat in AVG_CATEGORIES:
        return f"{val:.3f}"
    return f"{int(round(val))}"


def _soften_table_edges(table: Table) -> None:
    for cell in table.get_celld().values():
        cell.set_edgecolor(GRID)
        cell.set_linewidth(0.45)


def _blend(color_a: str, color_b: str, t: float) -> tuple[float, float, float]:
    a = np.asarray(to_rgb(color_a))
    b = np.asarray(to_rgb(color_b))
    return tuple((1 - t) * a + t * b)


def _score_to_facecolor(score: float) -> tuple[float, float, float]:
    score = max(0.0, min(1.0, score))
    if score >= 0.5:
        return _blend("#F7FBF8", GREEN, (score - 0.5) * 1.15)
    return _blend("#FFF8F3", ACCENT, (0.5 - score) * 1.15)


def _format_week_value(cat: str, value: Any) -> str:
    if pd.isna(value):
        return "—"
    if cat in AVG_CATEGORIES:
        return f"{float(value):.3f}"
    return f"{int(round(float(value)))}"


def _ordered_standings_rows(web_data: dict[str, Any]) -> list[dict[str, Any]]:
    return sorted(web_data.get("standings", []), key=lambda row: row.get("rank", 99))


def _standings_rank_map(web_data: dict[str, Any]) -> dict[str, int]:
    out: dict[str, int] = {}
    for row in _ordered_standings_rows(web_data):
        team = str(row.get("team", "")).strip()
        rank = row.get("rank")
        if team and rank is not None:
            try:
                out[team] = int(rank)
            except (TypeError, ValueError):
                continue
    return out


def _draw_results_subtable(
    ax,
    *,
    cats: dict[str, Any],
    away: str,
    home: str,
    category_list: list[str],
    title: str,
    title_color: str,
) -> None:
    ax.axis("off")
    # Reserve a band above the table so the section label does not overlap column headers.
    ax.text(
        0.03,
        0.92,
        title,
        ha="left",
        va="top",
        fontsize=10,
        color=title_color,
        weight="bold",
        transform=ax.transAxes,
    )
    nc = 1 + len(category_list)
    table = Table(ax, bbox=[0.02, 0.05, 0.96, 0.66])
    for j in range(nc):
        txt = "" if j == 0 else category_list[j - 1]
        cell = table.add_cell(0, j, 1 / nc, 0.18, text=txt, loc="center", facecolor="#EEF2EB")
        cell.get_text().set_fontsize(7)
        cell.get_text().set_weight("bold")
        cell.get_text().set_color(TEXT)

    for row_idx, (team, side_key) in enumerate([(away, "away"), (home, "home")], start=1):
        team_cell = table.add_cell(row_idx, 0, 1 / nc, 0.22, text=team, loc="center", facecolor="white")
        team_cell.get_text().set_fontsize(7.5)
        team_cell.get_text().set_weight("bold")
        team_cell.get_text().set_color(TEXT)
        for j, cat in enumerate(category_list, start=1):
            cell = cats.get(cat) or {}
            away_val = _parse_numeric_cat(cat, cell.get("away"))
            home_val = _parse_numeric_cat(cat, cell.get("home"))
            winner = _winner_side(away_val, home_val, cat)
            display = _fmt_cat_value(cat, cell.get(side_key))
            face = "white"
            fg = FOOT
            weight = "normal"
            if winner == "tie":
                face = LIGHT_GOLD
                fg = TEXT
            elif winner == side_key:
                face = LIGHT_GREEN
                fg = GREEN
                weight = "bold"
            cat_cell = table.add_cell(row_idx, j, 1 / nc, 0.22, text=display, loc="center", facecolor=face)
            cat_cell.get_text().set_fontsize(7.5)
            cat_cell.get_text().set_color(fg)
            cat_cell.get_text().set_weight(weight)

    _soften_table_edges(table)
    ax.add_table(table)


def render_results_slide(
    web_data: dict[str, Any],
    matchup: int,
    out_path: Path,
    *,
    slide_idx: int,
    slide_total: int,
) -> None:
    rows = [row for row in web_data.get("matchups", []) if row.get("week") == matchup]
    rows = sorted(rows, key=lambda row: (row.get("away_team", ""), row.get("home_team", "")))
    rows = rows or [{}]

    fig = new_figure()
    add_title(fig, f"Matchup {matchup} Results", "Compact head-to-head cards with batting and pitching splits")

    outer = fig.add_gridspec(
        3,
        2,
        left=CONTENT_LEFT,
        right=CONTENT_RIGHT,
        top=0.90,
        bottom=0.08,
        hspace=0.18,
        wspace=0.08,
    )

    for idx, matchup_row in enumerate(rows[:6]):
        r, c = divmod(idx, 2)
        card = outer[r, c].subgridspec(3, 1, height_ratios=[0.34, 0.33, 0.33], hspace=0.02)
        ax_head = fig.add_subplot(card[0, 0])
        ax_bat = fig.add_subplot(card[1, 0])
        ax_pit = fig.add_subplot(card[2, 0])
        for ax in (ax_head, ax_bat, ax_pit):
            ax.axis("off")
            ax.set_facecolor(BG)

        away = str(matchup_row.get("away_team", "—"))
        home = str(matchup_row.get("home_team", "—"))
        score = str(matchup_row.get("score", "—"))
        result = str(matchup_row.get("result", ""))
        cats = matchup_row.get("categories") or {}

        add_card(ax_head, facecolor="#FFFFFF", edgecolor=GRID)
        ax_head.add_patch(
            FancyBboxPatch(
                (0.02, 0.62),
                0.96,
                0.30,
                boxstyle="round,pad=0.01,rounding_size=0.02",
                facecolor="#EEF2EB",
                edgecolor="none",
                transform=ax_head.transAxes,
            )
        )
        away_color = GREEN if result == "Away" else TEXT
        home_color = GREEN if result == "Home" else TEXT
        ax_head.text(0.06, 0.77, away, ha="left", va="center", fontsize=12, weight="bold", color=away_color, transform=ax_head.transAxes)
        ax_head.text(0.94, 0.77, home, ha="right", va="center", fontsize=12, weight="bold", color=home_color, transform=ax_head.transAxes)
        if result == "Away":
            ax_head.text(0.02, 0.77, "◆", ha="left", va="center", fontsize=11, color=GREEN, transform=ax_head.transAxes)
        if result == "Home":
            ax_head.text(0.98, 0.77, "◆", ha="right", va="center", fontsize=11, color=GREEN, transform=ax_head.transAxes)

        score_box = FancyBboxPatch(
            (0.38, 0.68),
            0.24,
            0.18,
            boxstyle="round,pad=0.012,rounding_size=0.05",
            facecolor=ACCENT,
            edgecolor="#E56E25",
            linewidth=1.2,
            transform=ax_head.transAxes,
        )
        ax_head.add_patch(score_box)
        ax_head.text(0.50, 0.77, score, ha="center", va="center", fontsize=12, weight="bold", color="white", transform=ax_head.transAxes)

        add_card(ax_bat, facecolor="#FFFFFF", edgecolor=GRID)
        add_card(ax_pit, facecolor="#FFFFFF", edgecolor=GRID)
        _draw_results_subtable(ax_bat, cats=cats, away=away, home=home, category_list=BATTER_H2H_CATEGORIES, title="Batting", title_color=GREEN)
        _draw_results_subtable(ax_pit, cats=cats, away=away, home=home, category_list=PITCHER_H2H_CATEGORIES, title="Pitching", title_color=ACCENT)

    add_footer(fig, matchup=matchup, slide_idx=slide_idx, slide_total=slide_total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=BG, bbox_inches="tight", dpi=200)
    plt.close(fig)


def render_standings_slide(
    web_data: dict[str, Any],
    matchup: int,
    out_path: Path,
    *,
    slide_idx: int,
    slide_total: int,
) -> None:
    rows = _ordered_standings_rows(web_data)
    fig = new_figure()
    add_title(fig, "Standings", "1st place emphasized, playoff line highlighted")
    ax = fig.add_subplot(fig.add_gridspec(1, 1, left=0.06, right=0.94, top=0.90, bottom=0.09)[0, 0])
    ax.axis("off")
    add_card(ax, facecolor="#FFFFFF", edgecolor=GRID)

    legend_y = 0.93
    ax.text(0.03, legend_y, "1st", ha="left", va="center", fontsize=9, color=TEXT, weight="bold", transform=ax.transAxes)
    ax.add_patch(FancyBboxPatch((0.10, legend_y - 0.018), 0.04, 0.036, boxstyle="round,pad=0.01,rounding_size=0.01", facecolor=LIGHT_GOLD, edgecolor="none", transform=ax.transAxes))
    ax.text(0.18, legend_y, "Playoff line (Top 7)", ha="left", va="center", fontsize=9, color=TEXT, weight="bold", transform=ax.transAxes)
    ax.add_patch(FancyBboxPatch((0.44, legend_y - 0.018), 0.04, 0.036, boxstyle="round,pad=0.01,rounding_size=0.01", facecolor=LIGHT_GREEN, edgecolor="none", transform=ax.transAxes))

    headers = ["Rank", "Team", "W-L-T"]
    table = Table(ax, bbox=[0.04, 0.06, 0.92, 0.82])
    nc = len(headers)
    for j, header in enumerate(headers):
        cell = table.add_cell(0, j, 1 / nc, 0.065, text=header, loc="center", facecolor="#EEF2EB")
        cell.get_text().set_fontsize(11)
        cell.get_text().set_weight("bold")
        cell.get_text().set_color(TEXT)

    for i, row in enumerate(rows, start=1):
        try:
            rank = int(row.get("rank", i))
        except (TypeError, ValueError):
            rank = i
        if rank == 1:
            row_bg = LIGHT_GOLD
        elif rank <= 7:
            row_bg = LIGHT_GREEN
        else:
            row_bg = ROW_ALT if i % 2 == 0 else "#FFFFFF"

        values = [
            str(rank),
            str(row.get("team", "")),
            f"{row.get('wins', 0)}-{row.get('losses', 0)}-{row.get('ties', 0)}",
        ]
        for j, value in enumerate(values):
            cell = table.add_cell(i, j, 1 / nc, 0.056, text=value, loc="center", facecolor=row_bg)
            cell.get_text().set_fontsize(10.5)
            cell.get_text().set_color(TEXT)
            if rank == 1 and j in (0, 1):
                cell.get_text().set_weight("bold")

    _soften_table_edges(table)
    ax.add_table(table)
    add_footer(fig, matchup=matchup, slide_idx=slide_idx, slide_total=slide_total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=BG, bbox_inches="tight", dpi=200)
    plt.close(fig)


def render_summary_slide(
    image_path: Path,
    matchup: int,
    out_path: Path,
    *,
    slide_idx: int,
    slide_total: int,
) -> None:
    fig = new_figure()
    add_title(fig, "Cumulative Team Summary", "Existing highlight logic preserved inside the new carousel frame")

    ax = fig.add_subplot(fig.add_gridspec(1, 1, left=0.04, right=0.96, top=0.90, bottom=0.09)[0, 0])
    ax.axis("off")
    add_card(ax, facecolor="#FFFFFF", edgecolor=GRID)

    with Image.open(image_path) as im:
        im = im.convert("RGBA")
        image = np.asarray(im)
        img_w, img_h = im.size

    box_left, box_bottom, box_width, box_height = 0.055, 0.13, 0.89, 0.73
    image_aspect = img_w / img_h
    box_aspect = box_width / box_height
    if image_aspect >= box_aspect:
        draw_width = box_width
        draw_height = draw_width / image_aspect
    else:
        draw_height = box_height
        draw_width = draw_height * image_aspect
    image_ax = fig.add_axes(
        [
            box_left + (box_width - draw_width) / 2,
            box_bottom + (box_height - draw_height) / 2,
            draw_width,
            draw_height,
        ]
    )
    image_ax.imshow(image)
    image_ax.axis("off")

    add_footer(fig, matchup=matchup, slide_idx=slide_idx, slide_total=slide_total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=BG, bbox_inches="tight", dpi=200)
    plt.close(fig)


def _performance_score(series: pd.Series, *, inverse: bool) -> pd.Series:
    if len(series) <= 1:
        return pd.Series(1.0, index=series.index)
    ranks = series.rank(method="average", ascending=inverse)
    return 1 - (ranks - 1) / (len(series) - 1)


def _render_performance_table(ax, df: pd.DataFrame, cats: list[str], title: str, title_color: str, rank_map: dict[str, int]) -> None:
    ax.axis("off")
    add_card(ax, facecolor="#FFFFFF", edgecolor=GRID)
    add_section_header(ax, title, color=title_color)

    table = Table(ax, bbox=[0.015, 0.03, 0.97, 0.88])
    ordered = df.copy()
    ordered["_rank"] = ordered["Team"].map(rank_map).fillna(999).astype(int)
    ordered = ordered.sort_values(["_rank", "Team"]).reset_index(drop=True)

    headers = ["Team"] + cats
    nc = len(headers)
    for j, header in enumerate(headers):
        cell = table.add_cell(0, j, 1 / nc, 0.11, text=header, loc="center", facecolor="#EEF2EB")
        cell.get_text().set_fontsize(8)
        cell.get_text().set_weight("bold")
        cell.get_text().set_color(TEXT)

    scores: dict[str, pd.Series] = {}
    for cat in cats:
        scores[cat] = _performance_score(ordered[cat].astype(float), inverse=(cat in {"ERA", "WHIP"}))

    for i, (_, row) in enumerate(ordered.iterrows(), start=1):
        team_bg = ROW_ALT if i % 2 == 0 else "#FFFFFF"
        team_cell = table.add_cell(i, 0, 1 / nc, 0.067, text=str(row["Team"]), loc="center", facecolor=team_bg)
        team_cell.get_text().set_fontsize(8)
        team_cell.get_text().set_weight("bold")
        team_cell.get_text().set_color(TEXT)

        for j, cat in enumerate(cats, start=1):
            score = float(scores[cat].iloc[i - 1])
            cell = table.add_cell(
                i,
                j,
                1 / nc,
                0.067,
                text=_format_week_value(cat, row[cat]),
                loc="center",
                facecolor=_score_to_facecolor(score),
            )
            cell.get_text().set_fontsize(7.5)
            cell.get_text().set_color(TEXT)
            if score >= 0.82 or score <= 0.18:
                cell.get_text().set_weight("bold")

    _soften_table_edges(table)
    ax.add_table(table)


def render_performance_slide(
    week_df: pd.DataFrame,
    web_data: dict[str, Any],
    matchup: int,
    out_path: Path,
    *,
    slide_idx: int,
    slide_total: int,
) -> None:
    fig = new_figure()
    add_title(fig, "League Performance Matrix", "Every team, every category, in one branded slide")
    rank_map = _standings_rank_map(web_data)

    outer = fig.add_gridspec(2, 1, left=0.04, right=0.96, top=0.89, bottom=0.09, hspace=0.08)
    ax_bat = fig.add_subplot(outer[0, 0])
    ax_pit = fig.add_subplot(outer[1, 0])
    _render_performance_table(ax_bat, week_df, BATTER_H2H_CATEGORIES, "Batting", GREEN, rank_map)
    _render_performance_table(ax_pit, week_df, PITCHER_H2H_CATEGORIES, "Pitching", ACCENT, rank_map)

    add_footer(fig, matchup=matchup, slide_idx=slide_idx, slide_total=slide_total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=BG, bbox_inches="tight", dpi=200)
    plt.close(fig)


def _download_headshot(mlb_id: str, size: tuple[int, int] = (72, 72)) -> np.ndarray | None:
    try:
        response = requests.get(mlb_headshot_url(mlb_id), timeout=20)
        response.raise_for_status()
        with Image.open(BytesIO(response.content)) as im:
            im = im.convert("RGBA")
            resample = getattr(Image, "Resampling", Image).LANCZOS
            im = im.resize(size, resample)
            return np.asarray(im)
    except Exception:
        return None


def _draw_player_tile(ax, player: dict[str, Any], *, accent_color: str) -> None:
    ax.axis("off")
    add_card(ax, facecolor="#FFFFFF", edgecolor=GRID)
    ax.add_patch(FancyBboxPatch((0.03, 0.66), 0.08, 0.17, boxstyle="round,pad=0.01,rounding_size=0.02", facecolor=accent_color, edgecolor="none", transform=ax.transAxes))
    ax.text(0.07, 0.745, str(player.get("rank", "")), ha="center", va="center", fontsize=12, weight="bold", color="white", transform=ax.transAxes)

    photo = _download_headshot(str(player.get("mlb_id", "")))
    if photo is not None:
        ab = AnnotationBbox(OffsetImage(photo, zoom=0.55), (0.17, 0.60), frameon=False, xycoords=ax.transAxes)
        ax.add_artist(ab)

    ax.text(0.28, 0.72, str(player.get("player_name", "")), ha="left", va="center", fontsize=11, weight="bold", color=TEXT, transform=ax.transAxes)
    ax.text(
        0.28,
        0.58,
        f"{player.get('fantasy_team_abbrev', '')} · {player.get('team', '')}",
        ha="left",
        va="center",
        fontsize=8.5,
        color=FOOT,
        transform=ax.transAxes,
    )
    ax.text(
        0.92,
        0.72,
        f"{player.get('PerformanceScore', 0):.2f}",
        ha="right",
        va="center",
        fontsize=11,
        weight="bold",
        color=accent_color,
        transform=ax.transAxes,
    )

    stats = player.get("display_stats", [])[:6]
    base_x = 0.28
    for idx, (label, value) in enumerate(stats):
        x = base_x + idx * 0.11
        ax.text(x, 0.30, str(value), ha="left", va="center", fontsize=9.5, weight="bold", color=TEXT, transform=ax.transAxes)
        ax.text(x, 0.16, str(label), ha="left", va="center", fontsize=7.5, color=FOOT, transform=ax.transAxes)


def _draw_empty_section(ax, message: str) -> None:
    ax.axis("off")
    add_card(ax, facecolor="#FFFFFF", edgecolor=GRID)
    ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=11, color=FOOT, transform=ax.transAxes)


def render_mvp_slide(
    batters: list[dict[str, Any]],
    pitchers: list[dict[str, Any]],
    matchup: int,
    out_path: Path,
    *,
    slide_idx: int,
    slide_total: int,
) -> None:
    fig = new_figure()
    add_title(fig, "Matchup MVP", "Top batting and pitching performers for the scoring window")

    outer = fig.add_gridspec(2, 1, left=0.04, right=0.96, top=0.89, bottom=0.09, hspace=0.10)

    for slot, players, title, color in [
        (outer[0, 0], batters, "Batting", GREEN),
        (outer[1, 0], pitchers, "Pitching", ACCENT),
    ]:
        inner = slot.subgridspec(4, 1, height_ratios=[0.18, 0.27, 0.27, 0.27], hspace=0.08)
        header_ax = fig.add_subplot(inner[0, 0])
        header_ax.axis("off")
        add_card(header_ax, facecolor="#FFFFFF", edgecolor=GRID)
        add_section_header(header_ax, title, color=color)

        axes = [fig.add_subplot(inner[i, 0]) for i in range(1, 4)]
        if players:
            for ax, player in zip(axes, players[:3]):
                _draw_player_tile(ax, player, accent_color=color)
            for ax in axes[len(players[:3]):]:
                ax.axis("off")
        else:
            _draw_empty_section(axes[0], f"No qualified {title.lower()} data for this matchup.")
            axes[1].axis("off")
            axes[2].axis("off")

    add_footer(fig, matchup=matchup, slide_idx=slide_idx, slide_total=slide_total)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, facecolor=BG, bbox_inches="tight", dpi=200)
    plt.close(fig)
