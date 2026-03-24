"""
Fantasy-team–centric spring training outputs (Mallitalytics branding):

  • PNG  st_fantasy_team_chart.png   — team-level H2H comparison chart
  • PDF  st_fantasy_league_by_team.pdf — per-team player stat sheets
"""

from __future__ import annotations

from pathlib import Path

import matplotlib as mpl
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.backends.backend_pdf import PdfPages

from fantasyxii.config import (
    BRAND_NAME,
    COLORS,
    LEAGUE_NAME,
    SPRING_TRAINING_OUTPUT_DIR,
    setup_logging,
)

log = setup_logging("spring_training_team_report")

# ─── font / global style ─────────────────────────────────────────────────────
mpl.rcParams.update({
    "font.family":       "sans-serif",
    "font.sans-serif":   ["DejaVu Sans", "Arial", "Helvetica Neue", "sans-serif"],
    "font.size":         9,
    "text.color":        COLORS["text"],
    "axes.edgecolor":    "#cccccc",
    "axes.titlesize":    11,
    "axes.labelsize":    9,
    "xtick.labelsize":   8,
    "ytick.labelsize":   8,
    "figure.titlesize":  13,
})

BG  = COLORS["background"]
TC  = COLORS["text"]
ACC = COLORS["highlight"]
BAR = COLORS["bar"]
ACC2 = COLORS["accent"]
FOOT = COLORS["footer_fg"]

# ─── chart metrics (FantasyX vertical-bar style) ─────────────────────────────
# All categories in display order — includes AB and IP as ST context stats
CHART_METRICS = [
    "PA", "AB", "H",  "R",   "HR",  "TB",
    "RBI","SB", "OPS","IP",  "K",   "W",
    "QS", "SVHD","ERA","WHIP",
]

# lower-is-better — green bar means BELOW the mean (good), orange = above (bad)
LOWER_IS_BETTER = {"ERA", "WHIP"}

# Mallitalytics palette (matches FantasyX exactly)
C_ABOVE  = "#4E7B62"   # forest green  — above mean (good)
C_BELOW  = "#F97D34"   # orange        — below mean (bad)

# ─── column ordering for PDF tables ──────────────────────────────────────────
BAT_DISPLAY = ["Player", "G", "PA", "AB", "H", "R", "HR", "TB", "RBI", "SB", "BB", "SO", "OPS"]
PIT_DISPLAY = ["Player", "G", "GS", "IP", "W", "QS", "SV", "HLD", "SVHD", "K", "BB", "ERA", "WHIP", "K/9"]


# ─── helpers ─────────────────────────────────────────────────────────────────

def _v(x, nd: int = 2) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "—"
    if isinstance(x, (int, np.integer)):
        return str(int(x))
    f = float(x)
    if nd == 0:
        return str(int(round(f)))
    return f"{f:.{nd}f}"


def _col_fmts(cols: list[str]) -> dict[str, int]:
    fmts: dict[str, int] = {}
    for c in cols:
        if c in ("OPS", "AVG", "OBP", "SLG", "ERA", "WHIP"):
            fmts[c] = 3
        elif c in ("K/9", "BB%", "K%"):
            fmts[c] = 2
        elif c in ("IP",):
            fmts[c] = 1
        else:
            fmts[c] = 0
    return fmts


def _prep_display(df: pd.DataFrame, cols: list[str]) -> pd.DataFrame:
    available = [c for c in cols if c in df.columns]
    missing   = [c for c in cols if c not in df.columns]
    if missing:
        log.debug("Columns not present: %s", missing)
    out = df[available].copy()
    fmts = _col_fmts(available)
    for c in available:
        if c == "Player":
            out[c] = out[c].astype(str).str.strip()
        elif pd.api.types.is_float_dtype(out[c]):
            nd = fmts.get(c, 2)
            out[c] = out[c].map(lambda x, nd=nd: _v(x, nd))
        else:
            out[c] = out[c].fillna("—").astype(str)
    return out


# ─── PNG team comparison chart ────────────────────────────────────────────────

def render_team_comparison_chart(
    team_totals: pd.DataFrame,
    out_path: Path,
    *,
    title: str | None = None,
) -> Path:
    """
    FantasyX-style vertical bar grid.
    - One subplot per category (4 cols × 4 rows for 16 metrics)
    - X-axis = team abbreviations, sorted best→worst per metric
    - Green = above mean (good), Orange = below mean (bad)
    - Dashed mean line on each panel
    - Compact enough to read without zooming
    """
    tt = team_totals.copy() if not team_totals.empty else pd.DataFrame()
    if tt.empty:
        log.warning("No team totals — skipping team chart")
        return out_path

    metrics = [m for m in CHART_METRICS if m in tt.columns]

    # Use team abbreviation for x-axis labels
    if "abbrev" in tt.columns:
        tt["_label"] = tt["abbrev"].astype(str).str.upper()
    else:
        tt["_label"] = tt["fantasy_team"].astype(str).apply(
            lambda s: "".join(w[0] for w in s.split())[:4].upper()
        )

    ncols = 4
    nrows = int(np.ceil(len(metrics) / ncols))

    fig, axes = plt.subplots(nrows, ncols, figsize=(22, nrows * 5.2), dpi=130)
    fig.patch.set_facecolor(BG)
    axes_flat = np.array(axes).flatten()

    hdr = title or f"{LEAGUE_NAME}  —  Spring Training 2026  ·  Team totals by category"
    fig.suptitle(hdr, fontsize=22, fontweight="bold", color=TC, y=0.99)

    for i, metric in enumerate(metrics):
        ax = axes_flat[i]
        ax.set_facecolor(BG)

        is_low = metric in LOWER_IS_BETTER
        # sort best-first: ascending for lower-is-better, else descending
        sorted_df = tt.sort_values(metric, ascending=is_low).copy()
        vals = sorted_df[metric].fillna(0).astype(float).values
        labels = sorted_df["_label"].tolist()
        mean_val = float(np.nanmean(vals))

        bar_colors = [
            C_ABOVE if (v < mean_val if is_low else v >= mean_val) else C_BELOW
            for v in vals
        ]

        x = np.arange(len(labels))
        bars = ax.bar(x, vals, color=bar_colors, width=0.65, edgecolor="white", linewidth=0.4)

        # value annotations above bars
        nd = 3 if metric in ("OPS", "ERA", "WHIP") else 2 if metric in ("K/9",) else 1 if metric == "IP" else 0
        for bar, v in zip(bars, vals):
            label_txt = _v(v, nd)
            ax.text(
                bar.get_x() + bar.get_width() / 2,
                bar.get_height() + max(vals) * 0.01,
                label_txt,
                ha="center", va="bottom",
                fontsize=9, color=TC,
            )

        # mean dashed line
        ax.axhline(mean_val, color=TC, linestyle="--", linewidth=1.2,
                   alpha=0.55, label=f"Mean: {_v(mean_val, nd)}")

        ax.set_xticks(x)
        ax.set_xticklabels(labels, rotation=45, ha="right", fontsize=10, color=TC)
        ax.tick_params(axis="y", colors=TC, labelsize=9)
        ax.set_title(metric, fontsize=13, fontweight="bold", color=TC, pad=6)
        ax.set_xlabel("")
        ax.set_ylabel("")
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.spines["left"].set_color("#cccccc")
        ax.spines["bottom"].set_color("#cccccc")
        ax.legend(loc="upper right", frameon=False, labelcolor=TC, fontsize=9)
        ax.set_ylim(0, max(vals) * 1.18 if max(vals) > 0 else 1)

    # hide unused axes
    for j in range(len(metrics), len(axes_flat)):
        axes_flat[j].set_visible(False)

    plt.tight_layout(rect=[0, 0.01, 1, 0.982])
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path, bbox_inches="tight", facecolor=BG, dpi=130)
    plt.close(fig)
    log.info("Wrote team chart %s", out_path)
    return out_path


# ─── PDF per-team stat sheets ─────────────────────────────────────────────────

_COL_W_HINT = {
    "Player":  2.6,
    "G":       0.40, "GS": 0.42, "PA": 0.50, "AB": 0.50,
    "H":       0.40, "R":  0.40, "HR": 0.40, "TB": 0.40,
    "RBI":     0.44, "SB": 0.40, "CS": 0.40, "BB": 0.40,
    "SO":      0.40, "SF": 0.36, "HBP": 0.44,
    "OPS":     0.52, "AVG": 0.46, "OBP": 0.46, "SLG": 0.46,
    "W":       0.36, "L":  0.36, "QS": 0.40, "SV": 0.40,
    "HLD":     0.44, "SVHD": 0.52, "BS": 0.40,
    "IP":      0.52, "K":   0.36, "ERA": 0.52, "WHIP": 0.54,
    "K/9":     0.48, "BF":  0.44,
}


def _draw_table(ax: "plt.Axes", df: pd.DataFrame, title: str, section_color: str) -> None:
    ax.axis("off")
    if df.empty:
        ax.text(0.01, 0.85, title, fontsize=11, fontweight="bold", color=TC,
                transform=ax.transAxes)
        ax.text(0.01, 0.6, "No ST data found for rostered players in this group.",
                fontsize=9, color=FOOT, transform=ax.transAxes)
        return

    cols = list(df.columns)
    total_hint = sum(_COL_W_HINT.get(c, 0.55) for c in cols)
    col_widths  = [_COL_W_HINT.get(c, 0.55) / total_hint for c in cols]

    n_rows = len(df)
    row_h  = 0.040
    hdr_h  = 0.052
    title_h = 0.07
    needed_h = title_h + hdr_h + n_rows * row_h + 0.04

    # Title bar
    title_rect = plt.Rectangle((0, 1 - title_h), 1, title_h, color=section_color,
                                transform=ax.transAxes, clip_on=False)
    ax.add_patch(title_rect)
    ax.text(0.012, 1 - title_h * 0.42, title, transform=ax.transAxes,
            fontsize=10, fontweight="bold", color="white", va="center")

    ax.text(0.99, 1 - title_h * 0.42, f"{BRAND_NAME}",
            transform=ax.transAxes, fontsize=7.5, color="white",
            va="center", ha="right", style="italic")

    y_start = 1 - title_h
    # Header
    x = 0.0
    hdr_rect = plt.Rectangle((0, y_start - hdr_h), 1, hdr_h, color=BG,
                              transform=ax.transAxes, clip_on=False)
    ax.add_patch(hdr_rect)
    for ci, (col, cw) in enumerate(zip(cols, col_widths)):
        ha = "left" if col == "Player" else "center"
        ax.text(x + (0.006 if col == "Player" else cw / 2),
                y_start - hdr_h / 2,
                col, transform=ax.transAxes,
                fontsize=7.5, fontweight="bold", color=TC,
                va="center", ha=ha, clip_on=True)
        x += cw

    # Grid line below header
    ax.plot([0, 1], [y_start - hdr_h, y_start - hdr_h],
            color=ACC, linewidth=0.8, transform=ax.transAxes, clip_on=False)

    # Rows
    for ri, (_, row) in enumerate(df.iterrows()):
        row_y = y_start - hdr_h - ri * row_h
        if ri % 2 == 1:
            row_rect = plt.Rectangle((0, row_y - row_h), 1, row_h, color="#eeece6",
                                     transform=ax.transAxes, clip_on=False)
            ax.add_patch(row_rect)
        x = 0.0
        for ci, (col, cw) in enumerate(zip(cols, col_widths)):
            val = str(row[col])
            ha = "left" if col == "Player" else "center"
            pad = 0.006 if col == "Player" else cw / 2
            # truncate player name so it fits
            if col == "Player":
                max_chars = int(cw * 34)
                if len(val) > max_chars:
                    val = val[:max_chars - 1] + "…"
            ax.text(x + pad, row_y - row_h / 2, val,
                    transform=ax.transAxes,
                    fontsize=7.5, va="center", ha=ha, color=TC, clip_on=True)
            x += cw
        # separator line
        ax.plot([0, 1], [row_y - row_h, row_y - row_h],
                color=COLORS["grid"], linewidth=0.3,
                transform=ax.transAxes, clip_on=False, alpha=0.6)


def _page_for_team(
    pdf: PdfPages,
    team_name: str,
    bat_disp: pd.DataFrame,
    pit_disp: pd.DataFrame,
) -> None:
    n_bat = max(len(bat_disp), 0)
    n_pit = max(len(pit_disp), 0)

    fig = plt.figure(figsize=(13, 17), dpi=130)
    fig.patch.set_facecolor(BG)

    # — header band ——————————————————————————————
    hdr_ax = fig.add_axes([0, 0.955, 1, 0.045])
    hdr_ax.axis("off")
    hdr_ax.set_facecolor(BAR)
    hdr_ax.add_patch(plt.Rectangle((0, 0), 1, 1, color=BAR))
    hdr_ax.text(0.015, 0.5, team_name, fontsize=14, fontweight="bold",
                color="white", va="center")
    hdr_ax.text(0.985, 0.5, f"{LEAGUE_NAME}  ·  Spring Training 2026  ·  @{BRAND_NAME}",
                fontsize=8, color="white", va="center", ha="right")

    # — two table axes ——————————————————————————-
    gap   = 0.012
    foot  = 0.022
    total = 1.0 - 0.045 - gap - foot  # available height

    # split by row count (batters get proportionally more)
    bat_frac = 0.52 if n_bat > 0 and n_pit > 0 else (1.0 if n_bat > 0 else 0.0)
    pit_frac = 1.0 - bat_frac if n_pit > 0 else 0.0

    bat_h = total * bat_frac - (gap if n_pit > 0 else 0)
    pit_h = total * pit_frac

    bat_y = 1.0 - 0.045 - gap - bat_h
    pit_y = bat_y - pit_h - gap

    if n_bat > 0:
        ax_bat = fig.add_axes([0.015, bat_y, 0.970, bat_h])
        _draw_table(ax_bat, bat_disp, "Batters — sorted by PA", BAR)

    if n_pit > 0:
        ax_pit = fig.add_axes([0.015, pit_y, 0.970, pit_h])
        _draw_table(ax_pit, pit_disp, "Pitchers — sorted by IP", ACC)

    if n_bat == 0 and n_pit == 0:
        ax = fig.add_axes([0.1, 0.4, 0.8, 0.2])
        ax.axis("off")
        ax.text(0.5, 0.5, "No spring training data matched for this team.",
                ha="center", va="center", fontsize=12, color=FOOT)

    # footnote
    fig.text(0.5, 0.006,
             f"R/RBI/SB/W/QS/ERA from official boxscore feed · PA/H/HR/TB from Statcast Parquet · @{BRAND_NAME}",
             ha="center", fontsize=7, color=FOOT)

    pdf.savefig(fig, bbox_inches="tight")
    plt.close(fig)


def render_fantasy_roster_pdf(
    bdf: pd.DataFrame,
    pdf_pitch: pd.DataFrame,
    out_path: Path,
) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bdf       = bdf.copy()       if not bdf.empty       else pd.DataFrame()
    pdf_pitch = pdf_pitch.copy() if not pdf_pitch.empty else pd.DataFrame()

    if not bdf.empty and "PA" in bdf.columns:
        bdf = bdf.sort_values(["fantasy_team", "PA"], ascending=[True, False])
    if not pdf_pitch.empty and "IP" in pdf_pitch.columns:
        pdf_pitch = pdf_pitch.sort_values(["fantasy_team", "IP"], ascending=[True, False])

    teams = sorted(
        set(bdf["fantasy_team"].dropna().unique() if not bdf.empty else [])
        | set(pdf_pitch["fantasy_team"].dropna().unique() if not pdf_pitch.empty else [])
    )

    with PdfPages(out_path) as pdf:
        # ── cover ─────────────────────────────────────────────────────────────
        cover = plt.figure(figsize=(13, 17), dpi=130)
        cover.patch.set_facecolor(BG)
        cover.add_axes([0, 0, 1, 1]).axis("off")

        # orange bar
        cover.patches  # ensure axes exist
        ax0 = cover.axes[0]
        ax0.add_patch(plt.Rectangle((0, 0.72), 1, 0.18, color=ACC, zorder=2))
        ax0.add_patch(plt.Rectangle((0, 0.0),  1, 0.72, color=BG,  zorder=1))
        ax0.add_patch(plt.Rectangle((0, 0.90), 1, 0.10, color=BAR, zorder=3))
        ax0.set_xlim(0, 1); ax0.set_ylim(0, 1); ax0.axis("off")

        cover.text(0.5, 0.95, f"{BRAND_NAME}",
                   ha="center", fontsize=12, color="white", fontweight="bold")
        cover.text(0.5, 0.84, LEAGUE_NAME,
                   ha="center", fontsize=28, color="white", fontweight="bold")
        cover.text(0.5, 0.77, "Spring Training 2026 — Roster Breakdown",
                   ha="center", fontsize=16, color="white", style="italic")

        cover.text(0.5, 0.67,
                   f"One page per fantasy team  ·  {len(teams)} teams  ·  "
                   f"{len(bdf) if not bdf.empty else 0} batters matched  ·  "
                   f"{len(pdf_pitch) if not pdf_pitch.empty else 0} pitchers matched",
                   ha="center", fontsize=11, color=TC)

        cover.text(0.5, 0.57,
                   "Hitting categories:  PA · AB · H · R · HR · TB · RBI · SB · BB · SO · OPS\n"
                   "Pitching categories: IP · W · QS · SV · HLD · SVHD · K · BB · ERA · WHIP · K/9",
                   ha="center", fontsize=10, color=TC, linespacing=1.8)

        cover.text(0.5, 0.45,
                   "R / RBI / SB / W / QS / ERA / WHIP from official MLB boxscore.\n"
                   "PA / H / HR / TB / BB / SO / OPS from Statcast Parquet.\n"
                   "Batters sorted by PA (desc).  Pitchers sorted by IP (desc).",
                   ha="center", fontsize=9, color=FOOT, linespacing=1.6)

        cover.text(0.5, 0.03,
                   f"Generated by @{BRAND_NAME}  ·  Data: Mallitalytics MLB Warehouse",
                   ha="center", fontsize=8, color=FOOT)
        pdf.savefig(cover, bbox_inches="tight")
        plt.close(cover)

        # ── one page per team ──────────────────────────────────────────────────
        for team in teams:
            bb = (bdf[bdf["fantasy_team"] == team]
                  if not bdf.empty else pd.DataFrame()).copy()
            pp = (pdf_pitch[pdf_pitch["fantasy_team"] == team]
                  if not pdf_pitch.empty else pd.DataFrame()).copy()

            # map display_name → Player so _prep_display can find it
            for sub in (bb, pp):
                if "Player" not in sub.columns and "display_name" in sub.columns:
                    sub["Player"] = sub["display_name"]

            bat_disp = _prep_display(bb, BAT_DISPLAY)  if not bb.empty else pd.DataFrame()
            pit_disp = _prep_display(pp, PIT_DISPLAY)  if not pp.empty else pd.DataFrame()

            _page_for_team(pdf, str(team), bat_disp, pit_disp)

    log.info("Wrote PDF %s", out_path)
    return out_path


# ─── public entry point ───────────────────────────────────────────────────────

def write_team_outputs(
    team_totals: pd.DataFrame,
    bdf: pd.DataFrame,
    pdf_pitch: pd.DataFrame,
    out_dir: Path | None = None,
) -> tuple[Path, Path]:
    out = Path(out_dir) if out_dir else SPRING_TRAINING_OUTPUT_DIR
    png      = out / "st_fantasy_team_chart.png"
    pdf_path = out / "st_fantasy_league_by_team.pdf"
    render_team_comparison_chart(team_totals, png)
    render_fantasy_roster_pdf(bdf, pdf_pitch, pdf_path)
    return png, pdf_path
