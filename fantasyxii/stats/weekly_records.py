"""
Compares a week's stats to historical data — identifies top/worst performers
per category and flags league records.
"""

import pandas as pd

from fantasyxii.config import INVERSE_CATEGORIES, VALID_CATEGORIES


def analyze_weekly_records(
    latest_df: pd.DataFrame,
    history_df: pd.DataFrame,
    return_status: bool = False,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Find best and worst team per category for the latest week.
    When *return_status* is True and history exists, flags
    RECORD / TIED RECORD / WORST RECORD / TIED WORST RECORD.
    """
    top_rows: list[dict] = []
    worst_rows: list[dict] = []

    for cat in VALID_CATEGORIES:
        inv = cat in INVERSE_CATEGORIES

        if inv:
            best_val, worst_val = latest_df[cat].min(), latest_df[cat].max()
            best_team = latest_df.loc[latest_df[cat].idxmin(), "Team"]
            worst_team = latest_df.loc[latest_df[cat].idxmax(), "Team"]
        else:
            best_val, worst_val = latest_df[cat].max(), latest_df[cat].min()
            best_team = latest_df.loc[latest_df[cat].idxmax(), "Team"]
            worst_team = latest_df.loc[latest_df[cat].idxmin(), "Team"]

        sb, sw = "", ""

        if return_status and not history_df.empty:
            hb = history_df[cat].min() if inv else history_df[cat].max()
            hw = history_df[cat].max() if inv else history_df[cat].min()

            if inv:
                if best_val < hb:    sb = "RECORD"
                elif best_val == hb: sb = "TIED RECORD"
                if worst_val > hw:    sw = "WORST RECORD"
                elif worst_val == hw: sw = "TIED WORST RECORD"
            else:
                if best_val > hb:    sb = "RECORD"
                elif best_val == hb: sb = "TIED RECORD"
                if worst_val < hw:    sw = "WORST RECORD"
                elif worst_val == hw: sw = "TIED WORST RECORD"

        top_rows.append({"Category": cat, "Team": best_team, "Value": best_val, "Status": sb})
        worst_rows.append({"Category": cat, "Team": worst_team, "Value": worst_val, "Status": sw})

    df_top = pd.DataFrame(top_rows)
    df_worst = pd.DataFrame(worst_rows)

    if return_status:
        return df_top, df_worst
    return df_top.drop(columns=["Status"]), df_worst.drop(columns=["Status"])
