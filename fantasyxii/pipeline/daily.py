"""
FantasyXII – Daily Pipeline

Stages:

  1. schedule_freeze()  — earliest **regular-season** first pitch (skips ST) today or next 7 days + 1 min → freeze_time.json
  2. freeze_rosters()   — after freeze_time, snapshot every fantasy roster to CSV; set processed (GitHub Actions + local)
  3. extract_stats()    — MLB box scores for rostered players on a slate date (CI: pass yesterday; local: default freeze_time.json)
     Backfill options:  --roster-date (use a different day's roster) and --warehouse-dir (read local json.gz feeds)

GitHub Actions runs (1), (2), and (3) via separate workflows — see .docs/github_actions.md.

CLI: python -m fantasyxii daily schedule-freeze | freeze-rosters | extract-stats [--date YYYY-MM-DD] [--roster-date YYYY-MM-DD] [--warehouse-dir PATH]
"""

from __future__ import annotations

import gzip
import json
import logging
import os
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict

import pandas as pd
import requests
import statsapi
from pytz import timezone

from fantasyxii.config import (
    DAILY_ROSTERS_DIR,
    DAILY_STATS_DIR,
    FREEZE_TIME_FILE,
    LOG_DIR,
    MLB_ID_CACHE_FILE,
    setup_logging,
)
from fantasyxii.espn_client import connect_to_league
from fantasyxii.helpers.player_mapper import get_mlb_id

log = setup_logging("daily")

LOCAL_TZ = timezone("America/Santo_Domingo")
FREEZE_WINDOW_AFTER_MIN = 600  # max minutes after freeze_time to still accept a run (FantasyX parity)


def _parse_freeze_datetime(iso: str) -> datetime:
    """Parse freeze_time JSON string to timezone-aware local (Santo Domingo) datetime."""
    ft = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    if ft.tzinfo is None:
        return LOCAL_TZ.localize(ft)
    return ft.astimezone(LOCAL_TZ)


def _write_freeze_processed(processed: bool) -> None:
    with open(FREEZE_TIME_FILE) as f:
        data = json.load(f)
    data["processed"] = processed
    with open(FREEZE_TIME_FILE, "w") as f:
        json.dump(data, f, indent=2)


# ═══════════════════════════════════════════════════════════════════════════
# Stage 1: Schedule freeze time
# ═══════════════════════════════════════════════════════════════════════════

def schedule_freeze(*, lookahead_days: int = 7) -> None:
    """
    Find earliest **regular-season** MLB first pitch on **today** (America/Santo_Domingo), or on the
    next ``lookahead_days`` calendar days if that day has no regular-season games.

    Uses ``gameTypes=R`` on the Stats API so **spring training and exhibitions are ignored** for
    freeze time (they were skewing freeze to ST slates before opening day).

    Roster CSVs use ``date`` as the slate date (``rosters_{date}.csv``).
    """
    FREEZE_TIME_FILE.parent.mkdir(parents=True, exist_ok=True)
    local_today = datetime.now(LOCAL_TZ).date()

    for offset in range(lookahead_days + 1):
        d = (local_today + timedelta(days=offset)).isoformat()
        url = (
            f"https://statsapi.mlb.com/api/v1/schedule"
            f"?sportId=1&date={d}&gameTypes=R"
        )
        try:
            data = requests.get(url, timeout=45).json()
        except requests.RequestException as exc:
            log.warning("Schedule request failed for %s: %s", d, exc)
            continue

        if not data.get("dates"):
            continue

        block = data["dates"][0]
        games = block.get("games") or []
        if not games:
            continue

        times = [
            datetime.fromisoformat(g["gameDate"].replace("Z", "+00:00"))
            for g in games
        ]
        if not times:
            continue

        schedule_date = str(block.get("date", d))
        freeze = min(times).astimezone(LOCAL_TZ) + timedelta(minutes=1)

        payload = {
            "date": schedule_date,
            "freeze_time": freeze.isoformat(),
            "processed": False,
        }
        with open(FREEZE_TIME_FILE, "w") as f:
            json.dump(payload, f, indent=2)

        if offset == 0:
            log.info("Freeze time saved for slate %s: %s", schedule_date, freeze.isoformat())
        else:
            log.info(
                "No games on %s; next slate %s — freeze_time saved: %s",
                local_today.isoformat(),
                schedule_date,
                freeze.isoformat(),
            )
        return

    log.warning(
        "No regular-season (gameTypes=R) games from %s through %s "
        "(America/Santo_Domingo). freeze_time.json not updated.",
        local_today.isoformat(),
        (local_today + timedelta(days=lookahead_days)).isoformat(),
    )


# ═══════════════════════════════════════════════════════════════════════════
# Stage 2: Freeze rosters
# ═══════════════════════════════════════════════════════════════════════════

def freeze_rosters() -> None:
    """Snapshot every team's roster after freeze_time, within a post-freeze window."""
    with open(FREEZE_TIME_FILE) as f:
        fd = json.load(f)

    if fd.get("processed", False):
        log.info("freeze_time.json already processed — skipping")
        return

    date_str = str(fd["date"]).strip()
    today_sd = datetime.now(LOCAL_TZ).date().isoformat()
    if date_str != today_sd:
        log.info(
            "Slate date %s ≠ today %s (America/Santo_Domingo) — skipping "
            "(poll must align with freeze_time.json; run schedule-freeze for today’s slate).",
            date_str,
            today_sd,
        )
        return

    ft = _parse_freeze_datetime(fd["freeze_time"])
    now = datetime.now(LOCAL_TZ)

    if now < ft:
        log.info("Before freeze_time — skipping (now=%s freeze=%s)", now.isoformat(), ft.isoformat())
        return

    minutes_after = (now - ft).total_seconds() / 60
    # In GitHub Actions, only the workflow gate decides timing; avoid skipping a late poll.
    in_ci = os.environ.get("GITHUB_ACTIONS", "").lower() == "true"
    if not in_ci and minutes_after > FREEZE_WINDOW_AFTER_MIN:
        log.info(
            "Past freeze execution window (%d min after freeze) — skipping",
            FREEZE_WINDOW_AFTER_MIN,
        )
        return

    csv = DAILY_ROSTERS_DIR / date_str[:7] / f"rosters_{date_str}.csv"
    if csv.exists():
        log.warning("Freeze already exists for %s", date_str)
        _write_freeze_processed(True)
        return

    league = connect_to_league()
    rows: list[dict] = []
    for team in league.teams:
        tid = getattr(team, "team_id", None)
        tname = getattr(team, "team_name", None)
        for p in team.roster:
            rows.append({
                "date": date_str,
                "team_id": tid,
                "team_name": tname,
                "team_abbrev": team.team_abbrev,
                "player_name": p.name,
                "espn_id": p.playerId,
                "pro_team": p.proTeam,
                "lineup_slot": p.lineupSlot,
                "injured": p.injured,
                "acquisition_type": p.acquisitionType,
            })

    csv.parent.mkdir(parents=True, exist_ok=True)
    rdf = pd.DataFrame(rows)
    if "espn_id" in rdf.columns and not rdf.empty:
        rdf["espn_id"] = pd.to_numeric(rdf["espn_id"], errors="coerce").astype("Int64")
    rdf.to_csv(csv, index=False)
    _write_freeze_processed(True)
    log.info("Frozen %d players for %s -> %s", len(rows), date_str, csv)


# ═══════════════════════════════════════════════════════════════════════════
# Stage 3: Extract daily stats
# ═══════════════════════════════════════════════════════════════════════════

def _ip_to_float(ip_str: str) -> float:
    try:
        ip = float(ip_str)
        return int(ip) + (1 / 3 if ".1" in ip_str else 2 / 3 if ".2" in ip_str else 0)
    except (ValueError, TypeError):
        return 0.0


def _extract_from_warehouse(
    warehouse_dir: Path,
    date: str,
    ids: set,
) -> tuple[list[dict], list[dict]]:
    """
    Parse local MLB live-feed JSON.gz files for ``date`` from ``warehouse_dir``.

    Files are named ``game_<gamePk>_<YYYYMMDD>_feed_live.json.gz``.
    Returns ``(bat_rows, pit_rows)`` with the same dict keys produced by the
    ``statsapi`` loop so the rest of ``extract_stats`` is unchanged.
    """
    date_tag = date.replace("-", "")
    feed_files = sorted(warehouse_dir.glob(f"game_*_{date_tag}_feed_live.json.gz"))
    if not feed_files:
        log.warning("No warehouse feed files found for %s in %s", date, warehouse_dir)
        return [], []

    log.info("Found %d warehouse feed(s) for %s", len(feed_files), date)
    bat_rows: list[dict] = []
    pit_rows: list[dict] = []

    for feed_path in feed_files:
        with gzip.open(feed_path) as fh:
            data = json.load(fh)

        teams_meta = data.get("gameData", {}).get("teams", {})
        boxscore = data.get("liveData", {}).get("boxscore", {})
        decisions = data.get("liveData", {}).get("decisions", {})
        winner_id = str(decisions.get("winner", {}).get("id", ""))
        loser_id = str(decisions.get("loser", {}).get("id", ""))  # noqa: F841 (unused but kept for clarity)

        for side in ("home", "away"):
            team_name = teams_meta.get(side, {}).get("teamName", "")
            players = boxscore.get("teams", {}).get(side, {}).get("players", {})

            for _key, player in players.items():
                pid = str(player.get("person", {}).get("id", ""))
                if pid not in ids:
                    continue
                name = player.get("person", {}).get("fullName", "")
                st = player.get("stats", {})

                b = st.get("batting", {})
                if b and b.get("atBats") is not None:
                    h = int(b.get("hits", 0))
                    d_ = int(b.get("doubles", 0))
                    t_ = int(b.get("triples", 0))
                    hr = int(b.get("homeRuns", 0))
                    s_ = h - d_ - t_ - hr
                    tb = s_ + 2 * d_ + 3 * t_ + 4 * hr
                    ab = int(b.get("atBats", 0))
                    bb = int(b.get("baseOnBalls", 0))
                    obp = (h + bb) / (ab + bb) if (ab + bb) else 0
                    slg = tb / ab if ab else 0
                    bat_rows.append({
                        "date": date, "mlb_id": pid, "player_name": name, "team": team_name,
                        "AB": ab, "BB": bb, "K": int(b.get("strikeOuts", 0)),
                        "2B": d_, "3B": t_, "1B": s_, "H": h,
                        "R": int(b.get("runs", 0)), "HR": hr, "TB": tb,
                        "RBI": int(b.get("rbi", 0)), "SB": int(b.get("stolenBases", 0)),
                        "OBP": round(obp, 3), "SLG": round(slg, 3), "OPS": round(obp + slg, 3),
                    })

                p = st.get("pitching", {})
                if p and p.get("inningsPitched") not in (None, "0.0", "0"):
                    ip_s = str(p.get("inningsPitched", "0.0"))
                    ip = _ip_to_float(ip_s)
                    er = int(p.get("earnedRuns", 0))
                    pb = int(p.get("baseOnBalls", 0))
                    ph = int(p.get("hits", 0))
                    pk = int(p.get("strikeOuts", 0))
                    # Raw feed: wins/saves/holds are direct integer flags per game
                    w = 1 if (int(p.get("wins", 0)) > 0 or pid == winner_id) else 0
                    sv = int(p.get("saves", 0))
                    hd = int(p.get("holds", 0))
                    pit_rows.append({
                        "date": date, "mlb_id": pid, "player_name": name, "team": team_name,
                        "K": pk, "QS": 1 if ip >= 6 and er <= 3 else 0,
                        "W": w,
                        "ERA": round((er * 9 / ip) if ip else 0, 2),
                        "WHIP": round(((pb + ph) / ip) if ip else 0, 2),
                        "K/9": round((pk * 9 / ip) if ip else 0, 2),
                        "SVHD": sv + hd,
                        "IP": ip_s, "BB": pb, "ER": er, "H": ph,
                        "HR": int(p.get("homeRuns", 0)),
                        "Pitches": int(p.get("numberOfPitches", 0)),
                        "Strikes": int(p.get("strikes", 0)),
                    })

    log.info(
        "Warehouse: parsed %d batter lines, %d pitcher lines for %s",
        len(bat_rows), len(pit_rows), date,
    )
    return bat_rows, pit_rows


def extract_stats(
    *,
    stats_date: str | None = None,
    roster_date: str | None = None,
    warehouse_dir: str | Path | None = None,
) -> None:
    """
    Pull MLB box scores for every rostered player on the slate date.

    Args:
        stats_date:    Slate date for box scores (default: freeze_time.json date).
        roster_date:   Date of the roster CSV to use for fantasy ownership
                       (default: same as stats_date).  Useful for backfills when
                       no roster was captured on stats_date itself.
        warehouse_dir: Directory containing ``game_*_YYYYMMDD_feed_live.json.gz``
                       files.  When set, local feeds are parsed instead of calling
                       the Stats API — handy offline or for backfills.
    """
    from fantasyxii.helpers.dates import load_freeze_date

    date = stats_date if stats_date is not None else load_freeze_date()
    r_date = roster_date if roster_date is not None else date
    month = date[:7]
    r_month = r_date[:7]
    log.info("Extracting stats for %s (roster: %s)", date, r_date)

    roster_csv = DAILY_ROSTERS_DIR / r_month / f"rosters_{r_date}.csv"
    if not roster_csv.exists():
        log.warning("Roster not found: %s", roster_csv)
        return

    rosters = pd.read_csv(roster_csv)

    id_map: Dict[str, int] = {}
    if MLB_ID_CACHE_FILE.exists():
        with open(MLB_ID_CACHE_FILE) as f:
            id_map = json.load(f)

    rosters["_key"] = rosters["player_name"] + "|" + rosters["pro_team"]
    rosters["mlb_id"] = rosters["_key"].map(id_map)

    missing = rosters["mlb_id"].isna()
    if missing.any():
        log.info("Resolving %d players via MLB API", missing.sum())
        for idx, row in rosters[missing].iterrows():
            mid = get_mlb_id(row["player_name"], row["pro_team"])
            if mid:
                id_map[row["_key"]] = mid
                rosters.at[idx, "mlb_id"] = mid
            else:
                log.warning("Could not resolve: %s | %s", row["player_name"], row["pro_team"])
        MLB_ID_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(MLB_ID_CACHE_FILE, "w") as f:
            json.dump(id_map, f, indent=2)

    rosters.dropna(subset=["mlb_id"], inplace=True)
    rosters["mlb_id"] = rosters["mlb_id"].astype(int).astype(str)
    ids = set(rosters["mlb_id"])
    log.info("Tracking %d rostered players", len(ids))

    if "espn_id" not in rosters.columns:
        rosters["espn_id"] = pd.NA
    else:
        rosters["espn_id"] = pd.to_numeric(rosters["espn_id"], errors="coerce").astype("Int64")
    fantasy_join = (
        rosters[["mlb_id", "team_id", "team_name", "team_abbrev", "espn_id"]]
        .drop_duplicates(subset=["mlb_id"], keep="first")
        .rename(
            columns={
                "team_id": "fantasy_team_id",
                "team_name": "fantasy_team_name",
                "team_abbrev": "fantasy_team_abbrev",
            }
        )
    )

    if warehouse_dir is not None:
        bat_rows, pit_rows = _extract_from_warehouse(Path(warehouse_dir), date, ids)
    else:
        schedule = statsapi.schedule(start_date=date, end_date=date)
        bat_rows: list[dict] = []
        pit_rows: list[dict] = []

        for game in schedule:
            if game["game_date"] != date:
                continue
            box = statsapi.boxscore_data(game["game_id"])

            for side in ("home", "away"):
                team_name = box.get("teamInfo", {}).get(side, {}).get("teamName", "")
                for _pid, pd_ in box.get(side, {}).get("players", {}).items():
                    pid = str(pd_["person"]["id"])
                    if pid not in ids:
                        continue
                    name = pd_["person"].get("fullName", "")
                    st = pd_.get("stats", {})

                    b = st.get("batting", {})
                    if b:
                        h = int(b.get("hits", 0))
                        d_ = int(b.get("doubles", 0))
                        t_ = int(b.get("triples", 0))
                        hr = int(b.get("homeRuns", 0))
                        s_ = h - d_ - t_ - hr
                        tb = s_ + 2 * d_ + 3 * t_ + 4 * hr
                        ab = int(b.get("atBats", 0))
                        bb = int(b.get("baseOnBalls", 0))
                        obp = (h + bb) / (ab + bb) if (ab + bb) else 0
                        slg = tb / ab if ab else 0
                        bat_rows.append({
                            "date": date, "mlb_id": pid, "player_name": name, "team": team_name,
                            "AB": ab, "BB": bb, "K": int(b.get("strikeOuts", 0)),
                            "2B": d_, "3B": t_, "1B": s_, "H": h,
                            "R": int(b.get("runs", 0)), "HR": hr, "TB": tb,
                            "RBI": int(b.get("rbi", 0)), "SB": int(b.get("stolenBases", 0)),
                            "OBP": round(obp, 3), "SLG": round(slg, 3), "OPS": round(obp + slg, 3),
                        })

                    p = st.get("pitching", {})
                    if p:
                        ip_s = p.get("inningsPitched", "0.0")
                        ip = _ip_to_float(ip_s)
                        er = int(p.get("earnedRuns", 0))
                        pb = int(p.get("baseOnBalls", 0))
                        ph = int(p.get("hits", 0))
                        pk = int(p.get("strikeOuts", 0))
                        note = p.get("note", "")
                        sv = 1 if note.startswith("(S") else 0
                        pit_rows.append({
                            "date": date, "mlb_id": pid, "player_name": name, "team": team_name,
                            "K": pk, "QS": 1 if ip >= 6 and er <= 3 else 0,
                            "W": 1 if "(W" in note else 0,
                            "ERA": round((er * 9 / ip) if ip else 0, 2),
                            "WHIP": round(((pb + ph) / ip) if ip else 0, 2),
                            "K/9": round((pk * 9 / ip) if ip else 0, 2),
                            "SVHD": sv + int(p.get("holds", 0)),
                            "IP": ip_s, "BB": pb, "ER": er, "H": ph,
                            "HR": int(p.get("homeRuns", 0)),
                            "Pitches": int(p.get("numberOfPitches", 0)),
                            "Strikes": int(p.get("strikes", 0)),
                        })

    out = DAILY_STATS_DIR / month
    out.mkdir(parents=True, exist_ok=True)

    def _attach_fantasy(rows_list: list[dict]) -> pd.DataFrame:
        frame = pd.DataFrame(rows_list)
        if frame.empty:
            return frame
        frame["mlb_id"] = frame["mlb_id"].astype(str)
        return frame.merge(fantasy_join, on="mlb_id", how="left")

    bat_df = _attach_fantasy(bat_rows)
    pit_df = _attach_fantasy(pit_rows)

    bat_cols = [
        "date",
        "mlb_id",
        "espn_id",
        "player_name",
        "fantasy_team_id",
        "fantasy_team_name",
        "fantasy_team_abbrev",
        "team",
        "AB",
        "BB",
        "K",
        "2B",
        "3B",
        "1B",
        "H",
        "R",
        "HR",
        "TB",
        "RBI",
        "SB",
        "OBP",
        "SLG",
        "OPS",
    ]
    pit_cols = [
        "date",
        "mlb_id",
        "espn_id",
        "player_name",
        "fantasy_team_id",
        "fantasy_team_name",
        "fantasy_team_abbrev",
        "team",
        "K",
        "QS",
        "W",
        "ERA",
        "WHIP",
        "K/9",
        "SVHD",
        "IP",
        "BB",
        "ER",
        "H",
        "HR",
        "Pitches",
        "Strikes",
    ]
    if bat_df.empty:
        bat_df = pd.DataFrame(columns=bat_cols)
    else:
        bat_df = bat_df.reindex(columns=bat_cols)
    if pit_df.empty:
        pit_df = pd.DataFrame(columns=pit_cols)
    else:
        pit_df = pit_df.reindex(columns=pit_cols)

    bat_df.to_csv(out / f"batting_{date}.csv", index=False)
    pit_df.to_csv(out / f"pitching_{date}.csv", index=False)
    log.info("Saved %d batters, %d pitchers for %s", len(bat_rows), len(pit_rows), date)
