"""
FantasyXII – Z-Score Predictions Visualizer

Reads simulation CSV and produces a Mallitalytics-branded PNG table.
Does not run simulations — only visualization.

Output: outputs/weekly_predictions/week_XX_predictions.png
"""

import os
import re

import dataframe_image as dfi
import pandas as pd

from fantasyxii.config import PREDICTIONS_DIR, WEEKLY_PREDICTIONS_DIR, setup_logging
from fantasyxii.viz.branding import apply_table_styling

log = setup_logging("viz_predictions")


def _latest_csv(d: str | None = None) -> tuple[str | None, int | None]:
    d = d or str(PREDICTIONS_DIR)
    pat = re.compile(r"zscore_predictions_week(\d{2})\.csv")
    hits = [(int(m.group(1)), os.path.join(d, f)) for f in os.listdir(d) if (m := pat.match(f))]
    if not hits:
        return None, None
    week, path = max(hits)
    return path, week


def _render(csv: str, png: str, week: int) -> None:
    df = pd.read_csv(csv)
    nums = df.select_dtypes(include="number").columns
    styled = apply_table_styling(
        df.style.format({c: "{:.2f}" for c in nums}), latest_week=week
    )
    os.makedirs(os.path.dirname(png), exist_ok=True)
    dfi.export(styled, png)
    log.info("Prediction image -> %s", png)


def main(week: int | None = None, csv_path: str | None = None,
         png_path: str | None = None) -> None:
    if week is None or csv_path is None:
        found, fw = _latest_csv()
        if not found:
            raise FileNotFoundError("No prediction CSVs found. Run zscore simulator first.")
        week = week or fw
        csv_path = csv_path or found

    png_path = png_path or str(WEEKLY_PREDICTIONS_DIR / f"week_{week:02}_predictions.png")
    _render(csv_path, png_path, week)
