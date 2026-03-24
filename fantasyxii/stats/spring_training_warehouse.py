"""
Load Mallitalytics MLB warehouse Parquet (`pitches_enriched`) and aggregate
spring-training team & player summaries.

Data layout (typical):
  {MLB_WAREHOUSE_ROOT}/mlb/2026/spring_training/pitches_enriched/*.parquet
  {MLB_WAREHOUSE_ROOT}/mlb/2026/players_registry.json

Set env in FantasyXII `.env` — see `.env.example`.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pandas as pd

from fantasyxii.config import PROJECT_ROOT, spring_training_pitches_dir, setup_logging
from fantasyxii.helpers.player_mapper import (
    apply_people_search_fallback,
    registry_fuzzy_match_mlb_id,
    resolve_fantasy_roster_batch,
)
from fantasyxii.stats.spring_training_fantasy_metrics import (
    aggregate_fantasy_team_batting,
    aggregate_fantasy_team_pitching,
    compute_parquet_batter_stats,
    compute_parquet_pitcher_stats,
    join_fantasy_rosters,
    merge_batter_stats,
    merge_fantasy_team_totals,
    merge_pitcher_stats,
)
from fantasyxii.stats.spring_training_live_feed import load_live_feed_stats

log = setup_logging("spring_st")


def _primary_st_team_codes(series: pd.Series, *, max_labels: int = 3) -> str:
    """
    Most common team abbreviation(s) in ST pitch rows for a player.

    In spring training, Statcast rows often use **minor-league affiliate** codes for the
    batting/pitching team (split squad, non-roster invites, etc.). Multiple codes are
    joined with ``" / "`` when the player appeared under more than one affiliate.
    """
    s = series.dropna().astype(str).str.strip()
    if s.empty:
        return ""
    vc = s.value_counts()
    parts = [str(x) for x in vc.head(max_labels).index.tolist()]
    return " / ".join(parts)


def players_registry_path() -> Path | None:
    root = os.getenv("MLB_WAREHOUSE_ROOT")
    if not root:
        return None
    p = Path(root).expanduser() / "mlb" / "2026" / "players_registry.json"
    return p if p.is_file() else None


def load_players_registry() -> dict[str, dict]:
    p = players_registry_path()
    if not p:
        return {}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def mlb_id_to_name(registry: dict[str, dict]) -> dict[int, str]:
    out: dict[int, str] = {}
    for pid, row in registry.items():
        try:
            out[int(pid)] = row.get("fullName") or row.get("nameFirstLast") or str(pid)
        except (TypeError, ValueError):
            continue
    return out


def load_pitches_parquet(pitches_dir: Path | str) -> pd.DataFrame:
    """Read all Parquet files in directory (same as pandas.read_parquet on folder)."""
    path = Path(pitches_dir)
    if not path.is_dir():
        raise FileNotFoundError(f"Not a directory: {path}")
    log.info("Loading Parquet from %s …", path)
    df = pd.read_parquet(path, engine="pyarrow")
    log.info("Loaded %d pitch rows across %d games", len(df), df["game_pk"].nunique())
    return df


def augment_pitch_data(df: pd.DataFrame) -> pd.DataFrame:
    """Add batting team, pitching team, and PA-end mask."""
    df = df.copy()
    top = df["inning_topbot"].astype(str).str.lower().str.startswith("t")
    df["bat_team"] = np.where(top, df["away_team"], df["home_team"])
    df["pit_team"] = np.where(top, df["home_team"], df["away_team"])
    ev = df["events"]
    df["is_pa_end"] = ev.notna() & (ev.astype(str).str.len() > 0)
    return df


def team_record(df: pd.DataFrame) -> pd.DataFrame:
    """W–L by MLB team from max scores per game."""
    g = (
        df.groupby("game_pk", as_index=False)
        .agg(
            home_team=("home_team", "first"),
            away_team=("away_team", "first"),
            home_score=("home_score", "max"),
            away_score=("away_score", "max"),
        )
    )

    def _winner(r):
        if r["home_score"] > r["away_score"]:
            return r["home_team"]
        if r["away_score"] > r["home_score"]:
            return r["away_team"]
        return "Tie"

    g["winner"] = g.apply(_winner, axis=1)
    wins = g[g["winner"] != "Tie"]["winner"].value_counts()
    losses = []
    for _, r in g[g["winner"] != "Tie"].iterrows():
        loser = r["away_team"] if r["winner"] == r["home_team"] else r["home_team"]
        losses.append(loser)
    loss_counts = pd.Series(losses).value_counts()

    teams = sorted(set(g["home_team"]) | set(g["away_team"]))
    rows = []
    for t in teams:
        w, l = int(wins.get(t, 0)), int(loss_counts.get(t, 0))
        gp = w + l
        rows.append(
            {
                "team": t,
                "W": w,
                "L": l,
                "GP": gp,
                "Win%": round(w / gp, 3) if gp else 0.0,
            }
        )
    out = pd.DataFrame(rows).sort_values(["Win%", "W"], ascending=[False, False])
    return out.reset_index(drop=True)


def team_offense_pa(pa: pd.DataFrame) -> pd.DataFrame:
    """Per-team PA-end aggregates (xwOBA / xBA proxies from Statcast)."""
    ev = pa["events"].astype(str)

    def _hit(e: str) -> int:
        return int(e in ("single", "double", "triple", "home_run"))

    def _bb(e: str) -> int:
        return int(e in ("walk", "intent_walk"))

    def _k(e: str) -> int:
        return int(e == "strikeout")

    pa = pa.copy()
    pa["H"] = ev.map(_hit)
    pa["BB"] = ev.map(_bb)
    pa["SO"] = ev.map(_k)

    g = pa.groupby("bat_team", as_index=False).agg(
        PA=("events", "count"),
        H=("H", "sum"),
        BB=("BB", "sum"),
        SO=("SO", "sum"),
        xwOBA=("estimated_woba_using_speedangle", "mean"),
        xBA=("estimated_ba_using_speedangle", "mean"),
        xSLG=("estimated_slg_using_speedangle", "mean"),
    )
    return g.sort_values("xwOBA", ascending=False).reset_index(drop=True)


def batter_leaders(pa: pd.DataFrame, registry: dict[int, str], min_pa: int = 15) -> pd.DataFrame:
    """Top batters by xwOBA (min PA)."""
    g = (
        pa.groupby("batter", as_index=False)
        .agg(
            PA=("events", "count"),
            xwOBA=("estimated_woba_using_speedangle", "mean"),
            xBA=("estimated_ba_using_speedangle", "mean"),
            xSLG=("estimated_slg_using_speedangle", "mean"),
            bat_team=("bat_team", _primary_st_team_codes),
            raw_name=("player_name", "first"),
        )
    )
    g = g[g["PA"] >= min_pa]
    g["Player"] = g.apply(
        lambda r: registry.get(int(r["batter"]), r["raw_name"]),
        axis=1,
    )
    g = g.drop(columns=["raw_name"])
    g["mlb_id"] = g["batter"].astype(int)
    g = g.sort_values("xwOBA", ascending=False).head(25)
    return g[["Player", "bat_team", "PA", "xwOBA", "xBA", "xSLG", "mlb_id"]].reset_index(drop=True)


def pitcher_leaders(pa: pd.DataFrame, registry: dict[int, str], min_bf: int = 20) -> pd.DataFrame:
    """Pitchers by batters faced (PA ends) and K%."""
    ev = pa["events"].astype(str)
    pa = pa.copy()
    pa["_k"] = (ev == "strikeout").astype(int)
    pa["_bb"] = ev.isin(["walk", "intent_walk"]).astype(int)

    g = (
        pa.groupby("pitcher", as_index=False)
        .agg(
            BF=("events", "count"),
            K=("_k", "sum"),
            BB=("_bb", "sum"),
            pit_team=("pit_team", _primary_st_team_codes),
        )
    )
    g = g[g["BF"] >= min_bf]
    g["K%"] = (g["K"] / g["BF"]).round(3)
    g["BB%"] = (g["BB"] / g["BF"]).round(3)
    g["Player"] = g["pitcher"].map(lambda i: registry.get(int(i), str(i)))
    g["mlb_id"] = g["pitcher"].astype(int)
    g = g.sort_values("K%", ascending=False).head(25)
    return g[["Player", "pit_team", "BF", "K", "BB", "K%", "BB%", "mlb_id"]].reset_index(drop=True)


def _flatten_snapshot_rosters(snapshot_path: Path) -> list[dict]:
    """Rows for `resolve_fantasy_roster_batch` with fantasy team context."""
    with open(snapshot_path, encoding="utf-8") as f:
        snap = json.load(f)
    rows: list[dict] = []
    for team in snap.get("teams", []):
        ft = team.get("name") or ""
        fa = team.get("abbrev") or ""
        for pl in team.get("roster", []):
            rows.append(
                {
                    "fantasy_team": ft,
                    "fantasy_abbrev": fa,
                    "name": pl.get("name") or "",
                    "position": pl.get("position") or "",
                    "lineup_slot": pl.get("lineup_slot") or "",
                    "pro_team": pl.get("pro_team") or "",
                    "player_id": pl.get("player_id"),
                }
            )
    return rows


def _apply_registry_fallback(
    resolved: list[dict],
    mlb_id_to_name: dict[int, str],
) -> list[dict]:
    """If MLB roster API did not match, try high-threshold fuzzy match on warehouse registry."""
    out = []
    for row in resolved:
        if row.get("mlb_id") is not None or row.get("resolve_method") == "skipped_no_team":
            out.append(row)
            continue
        name = (row.get("name") or "").strip()
        if not name or not mlb_id_to_name:
            out.append(row)
            continue
        mid, ratio = registry_fuzzy_match_mlb_id(name, mlb_id_to_name, min_ratio=0.94)
        if mid is not None:
            r2 = dict(row)
            r2["mlb_id"] = mid
            r2["resolve_method"] = f"registry_fuzzy({ratio:.2f})"
            out.append(r2)
        else:
            out.append(row)
    return out


def batter_stats_all(
    pa: pd.DataFrame,
    registry: dict[int, str],
    *,
    min_pa: int = 1,
) -> pd.DataFrame:
    """Per-batter ST lines (not limited to top 25). ``bat_team`` = primary ST batting-side team code(s)."""
    g = (
        pa.groupby("batter", as_index=False)
        .agg(
            PA=("events", "count"),
            xwOBA=("estimated_woba_using_speedangle", "mean"),
            xBA=("estimated_ba_using_speedangle", "mean"),
            xSLG=("estimated_slg_using_speedangle", "mean"),
            bat_team=("bat_team", _primary_st_team_codes),
            raw_name=("player_name", "first"),
        )
    )
    g = g[g["PA"] >= min_pa]
    g["Player"] = g.apply(
        lambda r: registry.get(int(r["batter"]), r["raw_name"]),
        axis=1,
    )
    g = g.drop(columns=["raw_name"])
    g["mlb_id"] = g["batter"].astype(int)
    return g[
        ["Player", "bat_team", "PA", "xwOBA", "xBA", "xSLG", "mlb_id"]
    ].sort_values("xwOBA", ascending=False).reset_index(drop=True)


def pitcher_stats_all(
    pa: pd.DataFrame,
    registry: dict[int, str],
    *,
    min_bf: int = 1,
) -> pd.DataFrame:
    """Per-pitcher ST lines."""
    ev = pa["events"].astype(str)
    pa2 = pa.copy()
    pa2["_k"] = (ev == "strikeout").astype(int)
    pa2["_bb"] = ev.isin(["walk", "intent_walk"]).astype(int)

    g = (
        pa2.groupby("pitcher", as_index=False)
        .agg(
            BF=("events", "count"),
            K=("_k", "sum"),
            BB=("_bb", "sum"),
            pit_team=("pit_team", _primary_st_team_codes),
        )
    )
    g = g[g["BF"] >= min_bf]
    g["K%"] = (g["K"] / g["BF"]).round(3)
    g["BB%"] = (g["BB"] / g["BF"]).round(3)
    g["Player"] = g["pitcher"].map(lambda i: registry.get(int(i), str(i)))
    g["mlb_id"] = g["pitcher"].astype(int)
    return g[
        ["Player", "pit_team", "BF", "K", "BB", "K%", "BB%", "mlb_id"]
    ].sort_values("K%", ascending=False).reset_index(drop=True)


def build_fantasy_league_st_table(
    resolved: list[dict],
    pa: pd.DataFrame,
    registry: dict[int, str],
    *,
    min_pa: int = 1,
    min_bf: int = 1,
) -> pd.DataFrame:
    """
    One row per fantasy roster player with spring-training hitting/pitching columns
    (when they have PA/BF in the Parquet).

    Stats are always joined on **MLB player id** (``batter`` / ``pitcher`` in the feed).
    ``ST team (bat)`` / ``ST team (pit)`` come from the pitch file’s team fields: in ST these
    are often **minor-league affiliate** abbreviations, not the big-league club on ESPN.
    """
    bat = batter_stats_all(pa, registry, min_pa=min_pa)
    pit = pitcher_stats_all(pa, registry, min_bf=min_bf)
    bat_by = bat.set_index("mlb_id", drop=False)
    pit_by = pit.set_index("mlb_id", drop=False)

    rows_out: list[dict] = []
    for r in resolved:
        mid = r.get("mlb_id")
        row: dict = {
            "Fantasy team": r.get("fantasy_team", ""),
            "Tm": r.get("fantasy_abbrev", ""),
            "Player": r.get("name", ""),
            "Pos": r.get("position", ""),
            "ESPN pro": r.get("pro_team", ""),
            "ESPN id": r.get("player_id", ""),
            "MLB id": mid if mid is not None else "",
            "Match": r.get("resolve_method", ""),
        }
        if mid is not None and mid in bat_by.index:
            b = bat_by.loc[mid]
            if isinstance(b, pd.DataFrame):
                b = b.iloc[0]
            row["ST PA"] = int(b["PA"])
            row["ST xwOBA"] = round(float(b["xwOBA"]), 3) if pd.notna(b["xwOBA"]) else ""
            row["ST xBA"] = round(float(b["xBA"]), 3) if pd.notna(b["xBA"]) else ""
            row["ST team (bat)"] = b.get("bat_team", "") or ""
        else:
            row["ST PA"] = ""
            row["ST xwOBA"] = ""
            row["ST xBA"] = ""
            row["ST team (bat)"] = ""

        if mid is not None and mid in pit_by.index:
            p = pit_by.loc[mid]
            if isinstance(p, pd.DataFrame):
                p = p.iloc[0]
            row["ST BF"] = int(p["BF"])
            row["ST K%"] = float(p["K%"])
            row["ST BB%"] = float(p["BB%"])
            row["ST team (pit)"] = p.get("pit_team", "") or ""
        else:
            row["ST BF"] = ""
            row["ST K%"] = ""
            row["ST BB%"] = ""
            row["ST team (pit)"] = ""

        rows_out.append(row)

    df = pd.DataFrame(rows_out)
    if len(df):
        df = df.sort_values(["Fantasy team", "Player"], kind="stable").reset_index(drop=True)
    return df


def resolve_fantasy_league_for_st(
    snapshot_path: Path | None = None,
    *,
    registry_raw: dict[str, dict] | None = None,
) -> tuple[list[dict], dict]:
    """
    ESPN ``league_snapshot.json`` → MLB ids via Stats API roster (batched) + optional
    warehouse registry fuzzy fallback.

    Returns ``(resolved_rows, meta)`` where meta has counts.
    """
    snap_path = snapshot_path or (PROJECT_ROOT / ".docs" / "league_snapshot.json")
    if not snap_path.is_file():
        return [], {"snapshot": None, "n_players": 0}

    flat = _flatten_snapshot_rosters(snap_path)
    resolved = resolve_fantasy_roster_batch(flat, fuzzy=True, fuzzy_min_ratio=0.88)

    reg_map_names: dict[int, str] = {}
    if registry_raw:
        reg_map_names = mlb_id_to_name(registry_raw)

    if reg_map_names:
        resolved = _apply_registry_fallback(resolved, reg_map_names)

    # Prospects / non-40-man: MLB people/search (e.g. Kevin McGonigle not on 40-man in ST)
    resolved = apply_people_search_fallback(resolved)

    n_ok = sum(1 for r in resolved if r.get("mlb_id") is not None)
    meta = {
        "snapshot": str(snap_path.resolve()),
        "n_players": len(resolved),
        "n_resolved_mlb": n_ok,
        "n_unresolved": len(resolved) - n_ok,
    }
    return resolved, meta


def build_summary(
    pitches_dir: Path | str | None = None,
    min_pa: int = 15,
    min_bf: int = 20,
) -> dict:
    """Return dict of DataFrames + metadata for reporting."""
    pdir = Path(pitches_dir) if pitches_dir else spring_training_pitches_dir()
    if not pdir or not pdir.is_dir():
        raise FileNotFoundError(
            "Spring training Parquet folder not found. Set in `.env`:\n"
            "  MLB_SPRING_TRAINING_PITCHES_DIR=/full/path/to/pitches_enriched\n"
            "or\n"
            "  MLB_WAREHOUSE_ROOT=/full/path/to/.../data/warehouse\n"
            f"(resolved: {pdir!r})"
        )

    raw = load_pitches_parquet(pdir)
    df = augment_pitch_data(raw)
    pa = df[df["is_pa_end"]].copy()

    reg_path = players_registry_path()
    reg_map = mlb_id_to_name(load_players_registry()) if reg_path else {}

    bat = batter_leaders(pa, reg_map, min_pa=min_pa)
    pit = pitcher_leaders(pa, reg_map, min_bf=min_bf)

    reg_raw = load_players_registry() if reg_path else {}
    resolved, fantasy_meta = resolve_fantasy_league_for_st(registry_raw=reg_raw if reg_raw else None)

    out = {
        "meta": {
            "pitches_dir": str(pdir.resolve()),
            "players_registry": str(reg_path.resolve()) if reg_path else None,
            "games": int(df["game_pk"].nunique()),
            "pitch_rows": len(df),
            "pa_end_rows": len(pa),
        },
        "team_record": team_record(df),
        "team_offense": team_offense_pa(pa),
        "batters": bat,
        "pitchers": pit,
    }

    if fantasy_meta.get("n_players"):
        out["meta"]["fantasy_snapshot"] = fantasy_meta
        out["fantasy_league_st"] = build_fantasy_league_st_table(
            resolved,
            pa,
            reg_map,
            min_pa=1,
            min_bf=1,
        )
        fids = {r["mlb_id"] for r in resolved if r.get("mlb_id") is not None}
        if fids:
            bat_all = batter_stats_all(pa, reg_map, min_pa=min_pa)
            pit_all = pitcher_stats_all(pa, reg_map, min_bf=min_bf)
            out["fantasy_batters"] = (
                bat_all[bat_all["mlb_id"].isin(fids)]
                .drop(columns=["mlb_id"], errors="ignore")
                .head(40)
                .reset_index(drop=True)
            )
            out["fantasy_pitchers"] = (
                pit_all[pit_all["mlb_id"].isin(fids)]
                .drop(columns=["mlb_id"], errors="ignore")
                .head(40)
                .reset_index(drop=True)
            )

        # H2H-style counting stats: Parquet (PA/AB/H/HR/TB/BB/SO/OPS) + live feed (R/RBI/SB/W/QS/ERA/WHIP)
        pq_bat = compute_parquet_batter_stats(pa)
        pq_pit = compute_parquet_pitcher_stats(df)
        try:
            lf_bat, lf_pit = load_live_feed_stats()
        except FileNotFoundError as e:
            log.warning("Live feed not available: %s — R/RBI/SB/ERA will be 0/NA", e)
            lf_bat, lf_pit = pd.DataFrame(), pd.DataFrame()
        bat_fant = merge_batter_stats(pq_bat, lf_bat)
        pit_fant = merge_pitcher_stats(pq_pit, lf_pit)
        bdf_join, pdf_join = join_fantasy_rosters(bat_fant, pit_fant, resolved, reg_map)
        bat_tot = aggregate_fantasy_team_batting(bdf_join)
        pit_tot = aggregate_fantasy_team_pitching(pdf_join)
        out["fantasy_team_totals"] = merge_fantasy_team_totals(bat_tot, pit_tot)
        out["fantasy_roster_batters"] = bdf_join
        out["fantasy_roster_pitchers"] = pdf_join

    # Drop ids from main leaderboards for display
    out["batters"] = bat.drop(columns=["mlb_id"], errors="ignore")
    out["pitchers"] = pit.drop(columns=["mlb_id"], errors="ignore")
    return out
