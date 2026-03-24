"""
Spring training outputs: fantasy-team–centric **PNG chart** + **PDF** (Mallitalytics branding).

Optional: legacy MLB-wide PNG tables (dataframe_image), Markdown summary, HTML (`--html`).
"""

from __future__ import annotations

import webbrowser
from pathlib import Path

import pandas as pd
import pandas.api.types as ptypes
from dataframe_image import export as dfi_export

from fantasyxii.config import (
    BRAND_NAME,
    DOCS_DIR,
    LEAGUE_NAME,
    SPRING_TRAINING_OUTPUT_DIR,
    setup_logging,
)
from fantasyxii.stats.spring_training_warehouse import build_summary
from fantasyxii.viz.branding import apply_table_styling
from fantasyxii.viz.spring_training_html import write_branded_spring_training_html
from fantasyxii.viz.spring_training_team_report import write_team_outputs

log = setup_logging("spring_training_report")


def _style_df(df: pd.DataFrame, title: str) -> object:
    fmt = {c: "{:.3f}" for c in df.columns if ptypes.is_float_dtype(df[c])}
    sty = df.style.format(fmt, na_rep="—")
    return apply_table_styling(
        sty,
        title=title,
        latest_week=None,
        data_source="Mallitalytics MLB warehouse (spring training Parquet)",
    )


def _write_md(path: Path, summary: dict) -> None:
    lines = [
        f"# Spring training 2026 — {LEAGUE_NAME} (by fantasy team)",
        "",
        f"*Generated for Mallitalytics · {BRAND_NAME}*",
        "",
        "## Primary outputs",
        "",
        "- **Team comparison chart (PNG):** `outputs/spring_training/st_fantasy_team_chart.png`",
        "- **Roster book (PDF):** `outputs/spring_training/st_fantasy_league_by_team.pdf` — batters & pitchers under each fantasy team name, sorted by **PA** / **BF**.",
        "",
        "## Meta",
        "",
        f"- **Pitches directory:** `{summary['meta']['pitches_dir']}`",
        f"- **Players registry:** `{summary['meta']['players_registry']}`",
        f"- **Games:** {summary['meta']['games']}",
        f"- **Pitch rows:** {summary['meta']['pitch_rows']:,}",
        f"- **PA-end rows:** {summary['meta']['pa_end_rows']:,}",
        "",
        "H2H-style hitting stats (PA, AB, H, R, HR, TB, RBI, SB, BB, SO, OPS) are built from PA-end "
        "events; **R / RBI** use `des` text heuristics (approximate). Pitching uses mapped outs for **IP**, "
        "then WHIP / K/9. **SB** is rarely present in this feed.",
        "",
    ]
    fm = summary.get("meta", {}).get("fantasy_snapshot")
    if fm:
        lines += [
            "## Fantasy resolution",
            "",
            f"- **Snapshot:** `{fm.get('snapshot', '')}`",
            f"- **Roster players:** {fm.get('n_players', 0)} · **Resolved MLB id:** {fm.get('n_resolved_mlb', 0)} · **Unresolved:** {fm.get('n_unresolved', 0)}",
            "",
        ]
    if "fantasy_team_totals" in summary and len(summary["fantasy_team_totals"]):
        lines += [
            "## Fantasy team totals (spring training, summed roster)",
            "",
            summary["fantasy_team_totals"].to_markdown(index=False, floatfmt=".3f"),
            "",
        ]
    lines += [
        "## MLB spring training (reference)",
        "",
        "### Team records",
        "",
        summary["team_record"].to_markdown(index=False, floatfmt=".3f"),
        "",
        "### Top batters (min PA) — league-wide",
        "",
        summary["batters"].to_markdown(index=False, floatfmt=".3f"),
        "",
        "### Top pitchers (min BF) — league-wide",
        "",
        summary["pitchers"].to_markdown(index=False, floatfmt=".3f"),
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")
    log.info("Wrote %s", path)


def main(
    pitches_dir: str | None = None,
    out_dir: Path | None = None,
    min_pa: int = 15,
    min_bf: int = 20,
    *,
    open_browser: bool = False,
    write_html: bool = False,
    legacy_table_pngs: bool = False,
) -> None:
    summary = build_summary(pitches_dir=pitches_dir, min_pa=min_pa, min_bf=min_bf)

    out = Path(out_dir) if out_dir else SPRING_TRAINING_OUTPUT_DIR
    out.mkdir(parents=True, exist_ok=True)

    md_path = DOCS_DIR / "spring_training_summary.md"
    _write_md(md_path, summary)

    html_path: Path | None = None
    if write_html:
        html_path = write_branded_spring_training_html(summary)

    # Primary deliverables: team chart + PDF
    pdf_path: Path | None = None
    chart_path: Path | None = None
    if (
        "fantasy_team_totals" in summary
        and "fantasy_roster_batters" in summary
        and "fantasy_roster_pitchers" in summary
    ):
        chart_path, pdf_path = write_team_outputs(
            summary["fantasy_team_totals"],
            summary["fantasy_roster_batters"],
            summary["fantasy_roster_pitchers"],
            out_dir=out,
        )

    if legacy_table_pngs:
        dfi_export(_style_df(summary["team_record"], "Spring training — team records"), out / "st_team_records.png")
        dfi_export(
            _style_df(
                summary["team_offense"],
                "Spring training — team offense (PA-end, Statcast estimates)",
            ),
            out / "st_team_offense.png",
        )
        dfi_export(_style_df(summary["batters"], "Spring training — top batters (xwOBA)"), out / "st_batters.png")
        dfi_export(_style_df(summary["pitchers"], "Spring training — top pitchers (K%)"), out / "st_pitchers.png")

    print(f"Spring training → {out.resolve()}")
    print(f"Markdown → {md_path.resolve()}")
    if chart_path:
        print(f"Team chart (PNG) → {chart_path.resolve()}")
    if pdf_path:
        print(f"Roster PDF → {pdf_path.resolve()}")
    if html_path:
        print(f"HTML (optional) → {html_path.resolve()}")

    if open_browser and pdf_path and pdf_path.is_file():
        webbrowser.open(pdf_path.resolve().as_uri())
        print("Opened PDF in your default viewer.")
    elif open_browser and chart_path and chart_path.is_file():
        webbrowser.open(chart_path.resolve().as_uri())


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--pitches-dir", type=str, default=None)
    p.add_argument("--out", type=str, default=None)
    p.add_argument("--min-pa", type=int, default=15)
    p.add_argument("--min-bf", type=int, default=20)
    p.add_argument(
        "--open",
        action="store_true",
        help="Open the PDF (or team chart PNG) in your default app after generating",
    )
    p.add_argument(
        "--html",
        action="store_true",
        help="Also write .docs/spring_training_report.html",
    )
    p.add_argument(
        "--legacy-pngs",
        action="store_true",
        help="Also export league-wide PNG tables (team records, offense, top batters/pitchers)",
    )
    a = p.parse_args()
    main(
        pitches_dir=a.pitches_dir,
        out_dir=Path(a.out) if a.out else None,
        min_pa=a.min_pa,
        min_bf=a.min_bf,
        open_browser=a.open,
        write_html=a.html,
        legacy_table_pngs=a.legacy_pngs,
    )
