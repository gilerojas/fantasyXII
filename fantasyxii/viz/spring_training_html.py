"""
Shareable spring training report as a single HTML file (Mallitalytics branding).

Open in a browser or host alongside optional `.docs/mallitalytics_logo.png`.
"""

from __future__ import annotations

import html
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from fantasyxii.config import (
    BRAND_NAME,
    COLORS,
    DOCS_DIR,
    LEAGUE_NAME,
    spring_training_brand_logo_path,
    setup_logging,
)

log = setup_logging("spring_training_html")


def _df_to_html_table(df: pd.DataFrame, *, max_rows: int | None = None) -> str:
    if df is None or len(df) == 0:
        return "<p><em>No data.</em></p>"
    d = df.copy()
    if max_rows is not None and len(d) > max_rows:
        d = d.head(max_rows)
        note = f"<p class='note'>Showing first {max_rows} of {len(df)} rows.</p>"
    else:
        note = ""
    # Replace NaN for display
    d = d.fillna("—")
    tbl = d.to_html(
        index=False,
        classes="data",
        border=0,
        escape=True,
        float_format=lambda x: f"{x:.3f}" if isinstance(x, float) else str(x),
    )
    return note + tbl


def _hero_block(logo_basename: str | None) -> str:
    bg = COLORS["background"]
    tc = COLORS["text"]
    accent = COLORS["highlight"]
    bar = COLORS["bar"]
    img = ""
    if logo_basename:
        img = (
            f'<div class="logo-wrap"><img src="{html.escape(logo_basename)}" '
            f'alt="{html.escape(BRAND_NAME)}" class="brand-logo" /></div>'
        )
    return f"""
    <header class="hero" style="background: linear-gradient(135deg, {bg} 0%, #e8e4dc 100%);
        border-bottom: 4px solid {accent};">
      {img}
      <div class="hero-text">
        <p class="eyebrow" style="color:{bar};">{html.escape(BRAND_NAME)}</p>
        <h1>{html.escape(LEAGUE_NAME)} — Spring Training 2026</h1>
        <p class="sub">Statcast-enriched ST data · Mallitalytics warehouse</p>
      </div>
    </header>
    """


def write_branded_spring_training_html(
    summary: dict,
    out_path: Path | None = None,
    *,
    copy_logo_into_docs: bool = True,
) -> Path:
    """
    Write a standalone HTML file for sharing with your league.

    Place a PNG at ``.docs/mallitalytics_logo.png`` or set ``SPRING_TRAINING_LOGO`` in ``.env``.
    If ``copy_logo_into_docs`` and env logo is outside ``.docs``, copies next to HTML for portable links.
    """
    path = Path(out_path) if out_path else (DOCS_DIR / "spring_training_report.html")
    path.parent.mkdir(parents=True, exist_ok=True)

    logo_src: str | None = None
    lp = spring_training_brand_logo_path()
    if lp:
        if copy_logo_into_docs and lp.parent.resolve() != path.parent.resolve():
            dest = path.parent / lp.name
            try:
                shutil.copy2(lp, dest)
                logo_src = dest.name
            except OSError:
                logo_src = lp.as_uri()
        else:
            logo_src = lp.name if lp.parent.resolve() == path.parent.resolve() else lp.as_uri()

    meta = summary.get("meta", {})
    fm = meta.get("fantasy_snapshot") or {}

    sections: list[str] = []

    sections.append("<section class='card'><h2>About this report</h2>")
    sections.append(
        "<p>Metrics come from pitch-level Statcast-style fields (PA-end rows). "
        "<strong>xwOBA / xBA / xSLG</strong> are estimated where batted-ball data exists.</p>"
        "<p><strong>Team codes in ST:</strong> Player stats are keyed by <strong>MLB player id</strong>. "
        "The <code>ST team (bat)</code> / <code>ST team (pit)</code> columns come from the feed’s "
        "batting/pitching team fields — in spring training these are often <strong>minor-league affiliate</strong> "
        "abbreviations (split squads, non-roster invites), which can differ from the big-league club shown as "
        "<code>ESPN pro</code>.</p>"
    )
    if fm:
        sections.append(
            f"<p><strong>Fantasy snapshot:</strong> {html.escape(str(fm.get('snapshot', '')))}<br/>"
            f"Roster players: {fm.get('n_players', 0)} · "
            f"Resolved to MLB id: {fm.get('n_resolved_mlb', 0)} · "
            f"Unresolved: {fm.get('n_unresolved', 0)}</p>"
        )
        sections.append(
            "<p class='small'>ESPN → MLB uses 40-man roster matching, warehouse registry fuzzy match, "
            "then MLB <code>people/search</code> for prospects not yet on the 40-man.</p>"
        )
    sections.append("</section>")

    if "team_record" in summary:
        sections.append(
            "<section class='card'><h2>MLB team records (spring training)</h2>"
            + _df_to_html_table(summary["team_record"])
            + "</section>"
        )

    if "fantasy_league_st" in summary and len(summary["fantasy_league_st"]):
        sections.append(
            "<section class='card'><h2>Your league — every roster player vs ST</h2>"
            + _df_to_html_table(summary["fantasy_league_st"], max_rows=500)
            + "</section>"
        )

    if "team_offense" in summary:
        sections.append(
            "<section class='card'><h2>Team offense (PA-end)</h2>"
            + _df_to_html_table(summary["team_offense"])
            + "</section>"
        )

    if "batters" in summary:
        sections.append(
            "<section class='card'><h2>ST leaderboards — batters (min PA)</h2>"
            + _df_to_html_table(summary["batters"])
            + "</section>"
        )

    if "pitchers" in summary:
        sections.append(
            "<section class='card'><h2>ST leaderboards — pitchers (min BF)</h2>"
            + _df_to_html_table(summary["pitchers"])
            + "</section>"
        )

    ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    bg = COLORS["background"]
    tc = COLORS["text"]
    accent = COLORS["highlight"]
    foot = COLORS["footer_fg"]

    doc = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{html.escape(LEAGUE_NAME)} — Spring Training 2026 | {html.escape(BRAND_NAME)}</title>
  <style>
    :root {{
      --bg: {bg};
      --text: {tc};
      --accent: {accent};
      --foot: {foot};
    }}
    body {{
      font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
      margin: 0;
      background: #e5e2dc;
      color: var(--text);
      line-height: 1.45;
    }}
    .wrap {{ max-width: 1100px; margin: 0 auto; padding: 0 1rem 3rem; }}
    .hero {{ padding: 2rem 1.5rem 1.75rem; }}
    .hero .logo-wrap {{ text-align: center; margin-bottom: 1rem; }}
    .brand-logo {{ max-height: 72px; max-width: 280px; object-fit: contain; }}
    .hero-text {{ text-align: center; }}
    .hero h1 {{ margin: 0.3rem 0; font-size: 1.65rem; font-weight: 700; }}
    .eyebrow {{ font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.12em; font-weight: 600; margin: 0; }}
    .sub {{ margin: 0.5rem 0 0; color: var(--foot); font-size: 0.95rem; }}
    .card {{
      background: #fff;
      border-radius: 10px;
      padding: 1.25rem 1.5rem;
      margin-top: 1.25rem;
      box-shadow: 0 2px 12px rgba(46,58,67,0.08);
    }}
    .card h2 {{ margin-top: 0; font-size: 1.15rem; color: var(--text); border-left: 4px solid var(--accent); padding-left: 0.6rem; }}
    table.data {{ width: 100%; border-collapse: collapse; font-size: 0.82rem; }}
    table.data th {{ background: var(--bg); color: var(--text); text-align: left; padding: 0.45rem 0.5rem; border-bottom: 2px solid var(--accent); }}
    table.data td {{ padding: 0.35rem 0.5rem; border-bottom: 1px solid #e0ddd6; }}
    table.data tr:nth-child(even) td {{ background: #faf9f7; }}
    .note {{ font-size: 0.85rem; color: var(--foot); }}
    .small {{ font-size: 0.85rem; color: var(--foot); }}
    footer {{ text-align: center; padding: 2rem 1rem; color: var(--foot); font-size: 0.8rem; }}
    code {{ background: var(--bg); padding: 0.1rem 0.35rem; border-radius: 4px; font-size: 0.85em; }}
  </style>
</head>
<body>
  {_hero_block(logo_src)}
  <div class="wrap">
    {"".join(sections)}
    <footer>
      Created by @{html.escape(BRAND_NAME)} · {html.escape(LEAGUE_NAME)}<br/>
      Generated {html.escape(ts)}
    </footer>
  </div>
</body>
</html>
"""

    path.write_text(doc, encoding="utf-8")
    log.info("Wrote %s", path)
    return path
