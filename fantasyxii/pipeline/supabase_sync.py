"""
Local-only sync: Google Drive (rclone) -> Supabase warehouse.

Requires:
  SUPABASE_URL
  SUPABASE_SERVICE_ROLE_KEY  (writes + OpenAPI schema introspection)

Does not modify the existing Drive upload workflow; run this manually after
Drive has the files you want mirrored.

Usage:
  python -m fantasyxii supabase-sync --all
  python -m fantasyxii supabase-sync --date 2026-04-12
"""

from __future__ import annotations

import csv
import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date as date_cls
from io import StringIO
from pathlib import Path
from typing import Any, Iterable

import pandas as pd
import requests
from dotenv import load_dotenv
from postgrest.exceptions import APIError
from supabase import Client, create_client

from fantasyxii.config import PROJECT_ROOT, setup_logging
from fantasyxii.io.remote_data import (
    DEFAULT_STATS_REMOTE_BASE,
    DEFAULT_WEB_DATA_REMOTE,
    load_web_data_json,
)
from fantasyxii.pipeline.daily import _ip_to_float
from fantasyxii.pipeline.export_web import MATCHUP_ISO_BOUNDS

log = setup_logging("supabase_sync")

DEFAULT_ROSTERS_REMOTE_BASE = "mallitalytics:FantasyXII/data/processed/daily_rosters"
DEFAULT_DAILY_STATS_REMOTE_BASE = DEFAULT_STATS_REMOTE_BASE

ISO_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


def _load_supabase_dotenv(*, cli_env_file: str | None = None) -> None:
    """
    Load env files so supabase-sync works when secrets live in `.env.local`
    or in another repo (e.g. MalliHub `.env.local`).

    Order (later overrides earlier): `.env`, `.env.local`, FANTASYXII_ENV_FILE, --env-file.
    """
    root = PROJECT_ROOT
    load_dotenv(root / ".env")
    load_dotenv(root / ".env.local", override=True)
    extra = os.environ.get("FANTASYXII_ENV_FILE", "").strip()
    if extra:
        load_dotenv(Path(extra).expanduser(), override=True)
    if cli_env_file:
        load_dotenv(Path(cli_env_file).expanduser(), override=True)


def _require_env(name: str) -> str:
    v = os.environ.get(name, "").strip()
    if not v:
        raise RuntimeError(
            f"Missing required environment variable: {name}\n"
            "  Add it to fantasyXII/.env or fantasyXII/.env.local, or set FANTASYXII_ENV_FILE "
            "to another .env file (e.g. MalliHub/.env.local), or pass "
            "`python -m fantasyxii supabase-sync --env-file /path/to/.env.local ...`"
        )
    return v


def _resolve_service_role_key(*, key_file_cli: str | None = None) -> str:
    """
    MalliHub `.env.local` usually only has SUPABASE_ANON_KEY (browser-safe).
    Pipeline sync needs the service_role JWT (Dashboard → Settings → API → service_role).

    Resolution order:
      1. SUPABASE_SERVICE_ROLE_KEY
      2. FANTASYXII_SUPABASE_SERVICE_ROLE_KEY
      3. First line of file: --service-role-key-file, or SUPABASE_SERVICE_ROLE_KEY_FILE
    """
    for name in ("SUPABASE_SERVICE_ROLE_KEY", "FANTASYXII_SUPABASE_SERVICE_ROLE_KEY"):
        v = os.environ.get(name, "").strip()
        if v:
            return v

    path = (key_file_cli or os.getenv("SUPABASE_SERVICE_ROLE_KEY_FILE", "")).strip()
    if path:
        p = Path(path).expanduser()
        if p.is_file():
            first = p.read_text(encoding="utf-8").strip().splitlines()
            if first:
                key = first[0].strip()
                if key:
                    return key

    raise RuntimeError(
        "Missing Supabase service role key (required for supabase-sync upserts + schema discovery).\n"
        "  MalliHub's SUPABASE_ANON_KEY is not sufficient.\n"
        "  In Supabase Dashboard → Project Settings → API, copy the **service_role** secret (not anon).\n"
        "  Then either:\n"
        "    • Add SUPABASE_SERVICE_ROLE_KEY=... to fantasyXII/.env.local or the file you pass as --env-file\n"
        "    • Or put only the key in a file and use --service-role-key-file /path/to/key.txt\n"
        "    • Or set env SUPABASE_SERVICE_ROLE_KEY_FILE=/path/to/key.txt\n"
        "  Never commit the service role key or expose it to client-side Next.js code."
    )


def fetch_openapi_definitions(supabase_url: str, service_key: str) -> dict[str, Any]:
    """Requires service role; anon keys return 401 on OpenAPI."""
    url = supabase_url.rstrip("/") + "/rest/v1/"
    r = requests.get(
        url,
        headers={
            "apikey": service_key,
            "Authorization": f"Bearer {service_key}",
            "Accept": "application/openapi+json",
        },
        timeout=60,
    )
    r.raise_for_status()
    return r.json().get("definitions", {})


def table_property_columns(definitions: dict[str, Any], table: str) -> set[str]:
    props = definitions.get(table, {}).get("properties", {})
    return set(props.keys())


def rclone_lsf_recursive(remote_dir: str, *, timeout: int = 300) -> list[str]:
    try:
        proc = subprocess.run(
            ["rclone", "lsf", remote_dir, "--recursive"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise RuntimeError("rclone not found on PATH") from None
    if proc.returncode != 0:
        log.warning("rclone lsf failed %s: %s", remote_dir, proc.stderr[:500])
        return []
    return [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]


def rclone_cat(remote_path: str, *, timeout: int = 180) -> bytes | None:
    try:
        proc = subprocess.run(
            ["rclone", "cat", remote_path],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise RuntimeError("rclone not found on PATH") from None
    except subprocess.TimeoutExpired:
        log.warning("rclone cat timeout: %s", remote_path)
        return None
    if proc.returncode != 0:
        log.debug("rclone cat failed %s: %s", remote_path, proc.stderr.decode()[:200])
        return None
    return proc.stdout


def _parse_float(val: str | None, default: float = 0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except ValueError:
        return default


def _parse_int(val: str | None, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(float(val))
    except ValueError:
        return default


def _pick_first_db_col(db_cols: set[str], candidates: Iterable[str]) -> str | None:
    for c in candidates:
        if c in db_cols:
            return c
    return None


def _csv_first_nonempty(csv_row: dict[str, str], keys: tuple[str, ...]) -> str | None:
    """First present, non-empty CSV value among header aliases (strip whitespace)."""
    for k in keys:
        v = csv_row.get(k)
        if v is None:
            continue
        s = str(v).strip()
        if s:
            return s
    return None


def _id_value(raw: Any) -> int | str | None:
    """PostgREST accepts JSON numbers for integer columns; keep str if not numeric."""
    if raw is None:
        return None
    s = str(raw).strip()
    if not s:
        return None
    try:
        return int(float(s))
    except ValueError:
        return s


def _parse_bool_csv(val: str | None) -> bool | None:
    if val is None:
        return None
    s = str(val).strip().lower()
    if s in ("1", "true", "yes", "y", "t"):
        return True
    if s in ("0", "false", "no", "n", "f", ""):
        return False
    return None


def map_batting_row(csv_row: dict[str, str], db_cols: set[str], row_date: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "date" in db_cols:
        out["date"] = row_date
    mlb = _pick_first_db_col(db_cols, ("mlb_id",))
    if mlb and csv_row.get("mlb_id") not in (None, ""):
        iv = _id_value(csv_row.get("mlb_id"))
        if iv is not None:
            out[mlb] = iv
    esp = _pick_first_db_col(db_cols, ("espn_id",))
    if esp:
        iv = _id_value(csv_row.get("espn_id"))
        if iv is not None:
            out[esp] = iv
        elif csv_row.get("espn_id") not in (None, ""):
            out[esp] = str(csv_row.get("espn_id")).strip()
    pn = _pick_first_db_col(db_cols, ("player_name",))
    if pn:
        out[pn] = (csv_row.get("player_name") or "").strip()

    # Fantasy team: Drive may use roster-style headers (team_id, team_name, team_abbrev)
    # or extract_stats names (fantasy_team_*).
    for csv_keys, db_candidates in (
        (("fantasy_team_id", "team_id"), ("fantasy_team_id", "team_id")),
        (("fantasy_team_name", "team_name"), ("fantasy_team_name", "team_name")),
        (
            ("fantasy_team_abbrev", "fantasy_team_abbr", "team_abbrev"),
            ("fantasy_team_abbrev", "team_abbrev"),
        ),
    ):
        val = _csv_first_nonempty(csv_row, csv_keys)
        dbk = _pick_first_db_col(db_cols, db_candidates)
        if dbk and val:
            if dbk in ("team_id", "fantasy_team_id"):
                tid = _id_value(val)
                if tid is not None:
                    out[dbk] = tid
            else:
                out[dbk] = val

    mlb_team = _csv_first_nonempty(csv_row, ("team", "mlb_team", "pro_team"))
    db_team = _pick_first_db_col(db_cols, ("team", "mlb_team", "pro_team"))
    if db_team and mlb_team:
        out[db_team] = mlb_team

    stat_map = [
        ("AB", ("ab",)),
        ("BB", ("bb",)),
        ("K", ("k",)),
        ("2B", ("double_2b", "doubles", "b2", "x2b")),
        ("3B", ("triple_3b", "triples", "b3", "x3b")),
        ("1B", ("single_1b", "singles", "b1", "x1b")),
        ("H", ("h",)),
        ("R", ("r",)),
        ("HR", ("hr",)),
        ("TB", ("tb",)),
        ("RBI", ("rbi",)),
        ("SB", ("sb",)),
        ("OBP", ("obp",)),
        ("SLG", ("slg",)),
        ("OPS", ("ops",)),
    ]
    for csv_key, candidates in stat_map:
        dbk = _pick_first_db_col(db_cols, candidates)
        if not dbk:
            continue
        raw = csv_row.get(csv_key)
        if csv_key in ("OBP", "SLG", "OPS"):
            if dbk in db_cols:
                v = _parse_float(raw, float("nan"))
                if not (v != v):  # not NaN
                    out[dbk] = v
        else:
            out[dbk] = _parse_int(raw, 0)
    return out


def map_pitching_row(csv_row: dict[str, str], db_cols: set[str], row_date: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "date" in db_cols:
        out["date"] = row_date
    for src, candidates in (
        ("mlb_id", ("mlb_id",)),
        ("espn_id", ("espn_id",)),
        ("player_name", ("player_name",)),
    ):
        dbk = _pick_first_db_col(db_cols, candidates)
        if not dbk or csv_row.get(src) in (None, ""):
            continue
        if src in ("mlb_id", "espn_id"):
            iv = _id_value(csv_row.get(src))
            if iv is not None:
                out[dbk] = iv
        else:
            out[dbk] = str(csv_row[src]).strip()

    for csv_keys, db_candidates in (
        (("fantasy_team_id", "team_id"), ("fantasy_team_id", "team_id")),
        (("fantasy_team_name", "team_name"), ("fantasy_team_name", "team_name")),
        (
            ("fantasy_team_abbrev", "fantasy_team_abbr", "team_abbrev"),
            ("fantasy_team_abbrev", "team_abbrev"),
        ),
    ):
        val = _csv_first_nonempty(csv_row, csv_keys)
        dbk = _pick_first_db_col(db_cols, db_candidates)
        if dbk and val:
            if dbk in ("team_id", "fantasy_team_id"):
                tid = _id_value(val)
                if tid is not None:
                    out[dbk] = tid
            else:
                out[dbk] = val

    mlb_team = _csv_first_nonempty(csv_row, ("team", "mlb_team", "pro_team"))
    db_team = _pick_first_db_col(db_cols, ("team", "mlb_team", "pro_team"))
    if db_team and mlb_team:
        out[db_team] = mlb_team

    stat_map = [
        ("K", ("k",)),
        ("QS", ("qs",)),
        ("W", ("w",)),
        ("ERA", ("era",)),
        ("WHIP", ("whip",)),
        ("K/9", ("k9", "k_per_9")),
        ("SVHD", ("svhd",)),
        ("BB", ("bb",)),
        ("ER", ("er",)),
        ("H", ("h",)),
        ("HR", ("hr",)),
        ("Pitches", ("pitches",)),
        ("Strikes", ("strikes",)),
    ]
    for csv_key, candidates in stat_map:
        dbk = _pick_first_db_col(db_cols, candidates)
        if not dbk:
            continue
        raw = csv_row.get(csv_key)
        if csv_key in ("ERA", "WHIP", "K/9"):
            v = _parse_float(raw, float("nan"))
            if not (v != v):
                out[dbk] = v
        else:
            out[dbk] = _parse_int(raw, 0)

    ip_col = _pick_first_db_col(db_cols, ("ip",))
    if ip_col:
        ip_s = str(csv_row.get("IP") or "0")
        out[ip_col] = _ip_to_float(ip_s)
    return out


def map_roster_row(csv_row: dict[str, str], db_cols: set[str], row_date: str) -> dict[str, Any]:
    out: dict[str, Any] = {}
    if "date" in db_cols:
        out["date"] = row_date
    mapping = [
        ("team_id", ("team_id",)),
        ("team_name", ("team_name",)),
        ("team_abbrev", ("team_abbrev",)),
        ("player_name", ("player_name",)),
        ("espn_id", ("espn_id",)),
        ("pro_team", ("pro_team",)),
        ("lineup_slot", ("lineup_slot",)),
        ("injured", ("injured",)),
        ("acquisition_type", ("acquisition_type",)),
    ]
    for csv_key, candidates in mapping:
        dbk = _pick_first_db_col(db_cols, candidates)
        if dbk and csv_key in csv_row:
            val = csv_row[csv_key]
            if dbk in ("team_id", "espn_id"):
                iv = _id_value(val)
                if iv is not None:
                    out[dbk] = iv
            elif dbk == "injured":
                b = _parse_bool_csv(str(val) if val is not None else "")
                out[dbk] = b if b is not None else False
            else:
                out[dbk] = str(val).strip() if val is not None else None
    return out


def _chunked(rows: list[dict[str, Any]], size: int) -> Iterable[list[dict[str, Any]]]:
    for i in range(0, len(rows), size):
        yield rows[i : i + size]


def _normalize_conflict_value(col: str, val: Any) -> Any:
    if val is None or val == "":
        return val
    if col in ("espn_id", "team_id", "mlb_id", "fantasy_team_id"):
        return str(val).strip()
    if col == "date" and hasattr(val, "isoformat"):
        return str(val.isoformat())[:10]
    return val


def dedupe_rows_for_conflict(rows: list[dict[str, Any]], on_conflict: str) -> list[dict[str, Any]]:
    """
    Postgres rejects ON CONFLICT ... DO UPDATE when the same batch proposes two rows
    with identical conflict-key values. Drive CSVs can contain duplicate (date, espn_id)
    lines; keep the last row per key.
    """
    cols = [c.strip() for c in on_conflict.split(",") if c.strip()]
    if not cols or not rows:
        return rows
    by_key: dict[tuple[Any, ...], dict[str, Any]] = {}
    for r in rows:
        tup = tuple(_normalize_conflict_value(c, r.get(c)) for c in cols)
        if any(v is None or v == "" for v in tup):
            continue
        by_key[tup] = r
    return list(by_key.values())


def upsert_batches(
    client: Client,
    table: str,
    rows: list[dict[str, Any]],
    on_conflict: str,
    *,
    chunk_size: int = 300,
) -> None:
    before = len(rows)
    rows = dedupe_rows_for_conflict(rows, on_conflict)
    if len(rows) < before:
        log.warning(
            "%s: removed %d duplicate conflict key rows (%s) before upsert",
            table,
            before - len(rows),
            on_conflict,
        )
    for batch in _chunked(rows, chunk_size):
        if not batch:
            continue
        client.table(table).upsert(batch, on_conflict=on_conflict).execute()


def backfill_stats_teams_from_rosters_rpc(client: Client) -> None:
    """
    DB function copies team_id / team_name / team_abbrev from rosters onto batting_stats
    and pitching_stats for matching (date, espn_id). Requires migration
    20260413140000_backfill_stats_teams_from_rosters.sql on the Supabase project.
    """
    try:
        res = client.rpc("backfill_stats_teams_from_rosters").execute()
        log.info("backfill_stats_teams_from_rosters: %s", res.data)
    except APIError as e:
        msg = (e.message or "").lower()
        if e.code in ("PGRST202", "42883") or "could not find the function" in msg:
            log.warning(
                "Roster team backfill skipped: in Supabase SQL editor, run migration "
                "MalliHub/supabase/migrations/20260413140000_backfill_stats_teams_from_rosters.sql "
                "then re-run sync."
            )
            return
        raise


def upsert_web_snapshot_row(
    client: Client,
    web_row: dict[str, Any],
    on_conflict: str,
) -> None:
    """
    Upsert web_snapshots by week. Postgres returns 42P10 when ON CONFLICT columns do not
    match a unique index (e.g. table created before UNIQUE(week) existed). Then we
    update or insert by week in two steps.
    """
    week = int(web_row["week"])
    payload = web_row["payload"]
    try:
        client.table("web_snapshots").upsert(web_row, on_conflict=on_conflict).execute()
    except APIError as e:
        if e.code != "42P10":
            raise
        log.warning(
            "web_snapshots: ON CONFLICT(%s) not supported (missing UNIQUE on week); "
            "using update/insert. Add CONSTRAINT web_snapshots_week_unique UNIQUE (week).",
            on_conflict,
        )
        existing = (
            client.table("web_snapshots")
            .select("id")
            .eq("week", week)
            .limit(1)
            .execute()
        )
        if existing.data:
            client.table("web_snapshots").update({"payload": payload}).eq("week", week).execute()
        else:
            client.table("web_snapshots").insert({"week": week, "payload": payload}).execute()


def collect_dates_from_lsf(paths: list[str]) -> dict[str, dict[str, bool]]:
    """
    Return date -> flags for batting, pitching, rosters based on filenames under lsf output.
    """
    by_date: dict[str, dict[str, bool]] = {}
    for rel in paths:
        base = Path(rel).name
        m = ISO_DATE_RE.search(base)
        if not m:
            continue
        d = m.group(1)
        by_date.setdefault(d, {"batting": False, "pitching": False, "rosters": False})
        if base.startswith("batting_"):
            by_date[d]["batting"] = True
        elif base.startswith("pitching_"):
            by_date[d]["pitching"] = True
        elif base.startswith("rosters_"):
            by_date[d]["rosters"] = True
    return by_date


def parse_csv_bytes(raw: bytes) -> list[dict[str, str]]:
    text = raw.decode("utf-8", errors="replace")
    reader = csv.DictReader(StringIO(text))
    return [{k: (v if v is not None else "") for k, v in row.items()} for row in reader]


def sync_date_from_drive(
    *,
    client: Client,
    iso_date: str,
    stats_base: str,
    rosters_base: str,
    bat_cols: set[str],
    pit_cols: set[str],
    ros_cols: set[str],
    bat_conflict: str,
    pit_conflict: str,
    ros_conflict: str,
    do_batting: bool,
    do_pitching: bool,
    do_rosters: bool,
    dry_run: bool,
) -> tuple[dict[str, int], list[dict[str, Any]]]:
    ym = iso_date[:7]
    counts = {"batting": 0, "pitching": 0, "rosters": 0}
    row_reports: list[dict[str, Any]] = []

    if do_batting:
        path = f"{stats_base.rstrip('/')}/{ym}/batting_{iso_date}.csv"
        raw = rclone_cat(path)
        if raw:
            rows_in = parse_csv_bytes(raw)
            row_reports.append({"date": iso_date, **row_level_validate_csv("batting", rows_in)})
            rows_out = [map_batting_row(r, bat_cols, iso_date) for r in rows_in]
            rows_out = [r for r in rows_out if r.get("espn_id")]
            counts["batting"] = len(rows_out)
            if not dry_run and rows_out:
                upsert_batches(client, "batting_stats", rows_out, bat_conflict)
            log.info("batting %s: %d rows", iso_date, counts["batting"])

    if do_pitching:
        path = f"{stats_base.rstrip('/')}/{ym}/pitching_{iso_date}.csv"
        raw = rclone_cat(path)
        if raw:
            rows_in = parse_csv_bytes(raw)
            row_reports.append({"date": iso_date, **row_level_validate_csv("pitching", rows_in)})
            rows_out = [map_pitching_row(r, pit_cols, iso_date) for r in rows_in]
            rows_out = [r for r in rows_out if r.get("espn_id")]
            counts["pitching"] = len(rows_out)
            if not dry_run and rows_out:
                upsert_batches(client, "pitching_stats", rows_out, pit_conflict)
            log.info("pitching %s: %d rows", iso_date, counts["pitching"])

    if do_rosters:
        path = f"{rosters_base.rstrip('/')}/{ym}/rosters_{iso_date}.csv"
        raw = rclone_cat(path)
        if raw:
            rows_in = parse_csv_bytes(raw)
            rows_out = [map_roster_row(r, ros_cols, iso_date) for r in rows_in]
            rows_out = [r for r in rows_out if r.get("espn_id") and r.get("team_id") is not None]
            counts["rosters"] = len(rows_out)
            if not dry_run and rows_out:
                upsert_batches(client, "rosters", rows_out, ros_conflict)
            log.info("rosters %s: %d rows", iso_date, counts["rosters"])

    return counts, row_reports


def fetch_supabase_table_range(
    client: Client,
    table: str,
    start: str,
    end: str,
    *,
    page_size: int = 1000,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    offset = 0
    while True:
        q = (
            client.table(table)
            .select("*")
            .gte("date", start)
            .lte("date", end)
            .order("date", desc=False)
            .order("espn_id", desc=False)
            .range(offset, offset + page_size - 1)
        )
        res = q.execute()
        chunk = res.data or []
        out.extend(chunk)
        if len(chunk) < page_size:
            break
        offset += page_size
    return out


def _norm_team_abbrev(row: dict[str, Any]) -> str:
    for k in ("fantasy_team_abbrev", "fantasy_team_abbr", "team_abbrev"):
        v = row.get(k)
        if v is not None and str(v).strip():
            return str(v).strip()
    return ""


def attach_fantasy_team_from_rosters(
    stats_rows: list[dict[str, Any]],
    roster_rows: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Merge roster team_abbrev onto stat rows by (date, espn_id) when missing."""
    key_map: dict[tuple[str, str], str] = {}
    for r in roster_rows:
        d = str(r.get("date", ""))[:10]
        eid = str(r.get("espn_id", "")).strip()
        ab = str(r.get("team_abbrev", "")).strip()
        if d and eid and ab:
            key_map[(d, eid)] = ab

    enriched = []
    for s in stats_rows:
        s2 = dict(s)
        if not _norm_team_abbrev(s2):
            d = str(s2.get("date", ""))[:10]
            eid = str(s2.get("espn_id", "")).strip()
            ab = key_map.get((d, eid))
            if ab:
                s2["fantasy_team_abbrev"] = ab
                s2["team_abbrev"] = ab
        enriched.append(s2)
    return enriched


def _fantasy_abbrev_col(df: pd.DataFrame) -> str | None:
    if df.empty:
        return None
    if "fantasy_team_abbrev" in df.columns:
        return "fantasy_team_abbrev"
    if "team_abbrev" in df.columns:
        return "team_abbrev"
    return None


def team_category_totals_from_frames(
    bat: pd.DataFrame,
    pit: pd.DataFrame,
) -> dict[str, dict[str, float]]:
    """
    Aggregate counting + rate categories per fantasy_team_abbrev for one week.
    """
    out: dict[str, dict[str, float]] = {}

    def ensure(team: str) -> dict[str, float]:
        out.setdefault(team, {})
        return out[team]

    bat_ac = _fantasy_abbrev_col(bat)
    if not bat.empty and bat_ac:
        g = bat.groupby(bat_ac, dropna=False)
        for team, sub in g:
            if team is None or (isinstance(team, float) and pd.isna(team)):
                continue
            t = str(team).strip()
            if not t or t.lower() == "nan":
                continue
            o = ensure(t)
            o["H"] = float(sub["H"].sum()) if "H" in sub else 0.0
            o["R"] = float(sub["R"].sum()) if "R" in sub else 0.0
            o["HR"] = float(sub["HR"].sum()) if "HR" in sub else 0.0
            o["TB"] = float(sub["TB"].sum()) if "TB" in sub else 0.0
            o["RBI"] = float(sub["RBI"].sum()) if "RBI" in sub else 0.0
            o["SB"] = float(sub["SB"].sum()) if "SB" in sub else 0.0
            ab = float(sub["AB"].sum()) if "AB" in sub else 0.0
            bb = float(sub["BB"].sum()) if "BB" in sub else 0.0
            h = float(sub["H"].sum()) if "H" in sub else 0.0
            tb = float(sub["TB"].sum()) if "TB" in sub else 0.0
            if ab > 0:
                o["OPS"] = round((h + bb) / (ab + bb) + tb / ab, 3) if (ab + bb) > 0 else 0.0
            else:
                o["OPS"] = 0.0

    pit_ac = _fantasy_abbrev_col(pit)
    if not pit.empty and pit_ac:
        g = pit.groupby(pit_ac, dropna=False)
        for team, sub in g:
            if team is None or (isinstance(team, float) and pd.isna(team)):
                continue
            t = str(team).strip()
            if not t or t.lower() == "nan":
                continue
            o = ensure(t)
            o["K"] = float(sub["K"].sum()) if "K" in sub else 0.0
            o["QS"] = float(sub["QS"].sum()) if "QS" in sub else 0.0
            o["W"] = float(sub["W"].sum()) if "W" in sub else 0.0
            o["SVHD"] = float(sub["SVHD"].sum()) if "SVHD" in sub else 0.0
            ip = float(sub["IP"].sum()) if "IP" in sub else 0.0
            er = float(sub["ER"].sum()) if "ER" in sub else 0.0
            bb = float(sub["BB"].sum()) if "BB" in sub else 0.0
            h = float(sub["H"].sum()) if "H" in sub else 0.0
            k = float(sub["K"].sum()) if "K" in sub else 0.0
            o["IP"] = ip
            if ip > 0:
                o["ERA"] = round((er * 9.0) / ip, 3)
                o["WHIP"] = round((bb + h) / ip, 3)
                o["K/9"] = round((k * 9.0) / ip, 3)
            else:
                o["ERA"] = 0.0
                o["WHIP"] = 0.0
                o["K/9"] = 0.0

    return out


def _coerce_snapshot_value(v: Any) -> float | None:
    if v is None or v == "-":
        return None
    if isinstance(v, (int, float)):
        if isinstance(v, float) and (pd.isna(v) or v != v):
            return None
        return float(v)
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def validate_week_against_payload(
    week: int,
    payload: dict[str, Any],
    client: Client,
    *,
    tol: float = 0.05,
) -> dict[str, Any]:
    start, end = MATCHUP_ISO_BOUNDS.get(week, (None, None))
    if not start or not end:
        return {"week": week, "skipped": True, "reason": "no bounds"}

    bats = fetch_supabase_table_range(client, "batting_stats", start, end)
    pits = fetch_supabase_table_range(client, "pitching_stats", start, end)
    ros = fetch_supabase_table_range(client, "rosters", start, end)

    bats = attach_fantasy_team_from_rosters(bats, ros)
    pits = attach_fantasy_team_from_rosters(pits, ros)

    bat_df = pd.DataFrame(bats)
    pit_df = pd.DataFrame(pits)
    # Normalize column names for aggregation (snake -> ESPN-style where needed)
    rename_bat = {}
    for a, b in (
        ("ab", "AB"),
        ("bb", "BB"),
        ("h", "H"),
        ("r", "R"),
        ("hr", "HR"),
        ("tb", "TB"),
        ("rbi", "RBI"),
        ("sb", "SB"),
    ):
        if a in bat_df.columns and b not in bat_df.columns:
            rename_bat[a] = b
    if rename_bat:
        bat_df = bat_df.rename(columns=rename_bat)

    rename_pit = {}
    for a, b in (
        ("k", "K"),
        ("qs", "QS"),
        ("w", "W"),
        ("svhd", "SVHD"),
        ("ip", "IP"),
        ("er", "ER"),
        ("bb", "BB"),
        ("h", "H"),
    ):
        if a in pit_df.columns and b not in pit_df.columns:
            rename_pit[a] = b
    if rename_pit:
        pit_df = pit_df.rename(columns=rename_pit)

    totals = team_category_totals_from_frames(bat_df, pit_df)

    matchups = [m for m in payload.get("matchups", []) if m.get("week") == week]
    mismatches: list[dict[str, Any]] = []

    for m in matchups:
        home = m.get("home_team")
        away = m.get("away_team")
        cats = m.get("categories") or {}
        for cat, sides in cats.items():
            hv = _coerce_snapshot_value(sides.get("home"))
            av = _coerce_snapshot_value(sides.get("away"))
            ch = totals.get(home, {}).get(cat)
            ca = totals.get(away, {}).get(cat)
            if hv is None or av is None:
                continue
            if ch is None or ca is None:
                mismatches.append(
                    {
                        "matchup": f"{away}@{home}",
                        "category": cat,
                        "reason": "missing_recomputed",
                        "snapshot_home": hv,
                        "snapshot_away": av,
                        "computed_home": ch,
                        "computed_away": ca,
                    }
                )
                continue
            if abs(ch - hv) > tol or abs(ca - av) > tol:
                mismatches.append(
                    {
                        "matchup": f"{away}@{home}",
                        "category": cat,
                        "snapshot_home": hv,
                        "snapshot_away": av,
                        "computed_home": ch,
                        "computed_away": ca,
                        "delta_home": round(ch - hv, 4),
                        "delta_away": round(ca - av, 4),
                    }
                )

    return {
        "week": week,
        "date_range": [start, end],
        "matchups_checked": len(matchups),
        "mismatch_count": len(mismatches),
        "mismatches": mismatches[:200],
        "teams_with_totals": sorted(totals.keys()),
    }


def row_level_validate_csv(
    kind: str,
    rows: list[dict[str, str]],
) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    if kind == "batting":
        for i, r in enumerate(rows):
            try:
                h = _parse_int(r.get("H"))
                one = _parse_int(r.get("1B"))
                two = _parse_int(r.get("2B"))
                three = _parse_int(r.get("3B"))
                hr = _parse_int(r.get("HR"))
                tb = _parse_int(r.get("TB"))
                if h != one + two + three + hr:
                    issues.append({"row": i, "type": "H_components", "player": r.get("player_name")})
                exp_tb = one + 2 * two + 3 * three + 4 * hr
                if tb != exp_tb:
                    issues.append({"row": i, "type": "TB_components", "player": r.get("player_name")})
            except Exception as exc:  # noqa: BLE001
                issues.append({"row": i, "type": "error", "error": str(exc)})
    elif kind == "pitching":
        for i, r in enumerate(rows):
            ip_s = str(r.get("IP") or "0")
            ip = _ip_to_float(ip_s)
            er = _parse_int(r.get("ER"))
            bb = _parse_int(r.get("BB"))
            h = _parse_int(r.get("H"))
            k = _parse_int(r.get("K"))
            era = _parse_float(r.get("ERA"))
            whip = _parse_float(r.get("WHIP"))
            k9 = _parse_float(r.get("K/9"))
            if ip <= 0:
                continue
            if round((er * 9) / ip, 2) != round(era, 2):
                issues.append({"row": i, "type": "ERA", "player": r.get("player_name")})
            if round((bb + h) / ip, 2) != round(whip, 2):
                issues.append({"row": i, "type": "WHIP", "player": r.get("player_name")})
            if round((k * 9) / ip, 2) != round(k9, 2):
                issues.append({"row": i, "type": "K9", "player": r.get("player_name")})
    return {"kind": kind, "issues": issues[:500], "issue_count": len(issues)}


def run(
    *,
    sync_all: bool,
    iso_date: str | None,
    dry_run: bool,
    no_validate: bool,
    validate_all_weeks: bool,
    reports_dir: Path,
    stats_remote: str | None,
    rosters_remote: str | None,
    web_remote: str | None,
    max_workers: int,
    env_file: str | None = None,
    service_role_key_file: str | None = None,
) -> int:
    _load_supabase_dotenv(cli_env_file=env_file)
    supabase_url = _require_env("SUPABASE_URL")
    service_key = _resolve_service_role_key(key_file_cli=service_role_key_file)

    definitions = fetch_openapi_definitions(supabase_url, service_key)
    bat_cols = table_property_columns(definitions, "batting_stats")
    pit_cols = table_property_columns(definitions, "pitching_stats")
    ros_cols = table_property_columns(definitions, "rosters")
    web_cols = table_property_columns(definitions, "web_snapshots")

    if not bat_cols or not pit_cols or not ros_cols:
        log.error(
            "OpenAPI schema missing expected tables. "
            "Check SUPABASE_SERVICE_ROLE_KEY and table names batting_stats, pitching_stats, rosters."
        )
        return 1

    log.info(
        "Discovered columns batting=%d pitching=%d rosters=%d web=%d",
        len(bat_cols),
        len(pit_cols),
        len(ros_cols),
        len(web_cols),
    )

    bat_conflict = os.getenv("SUPABASE_BAT_CONFLICT", "date,espn_id")
    pit_conflict = os.getenv("SUPABASE_PIT_CONFLICT", "date,espn_id")
    ros_conflict = os.getenv("SUPABASE_ROSTER_CONFLICT", "date,espn_id,team_id")
    web_conflict = os.getenv("SUPABASE_WEB_CONFLICT", "week")

    client = create_client(supabase_url, service_key)

    stats_base = stats_remote or os.getenv(
        "FANTASYXII_DAILY_STATS_REMOTE_BASE", DEFAULT_DAILY_STATS_REMOTE_BASE
    )
    rosters_base = rosters_remote or os.getenv(
        "FANTASYXII_ROSTERS_REMOTE_BASE", DEFAULT_ROSTERS_REMOTE_BASE
    )

    dates_to_sync: list[tuple[str, dict[str, bool]]] = []

    if sync_all:
        stat_paths = rclone_lsf_recursive(stats_base)
        ros_paths = rclone_lsf_recursive(rosters_base)
        merged = collect_dates_from_lsf(stat_paths)
        for d, flags in collect_dates_from_lsf(ros_paths).items():
            merged.setdefault(d, {"batting": False, "pitching": False, "rosters": False})
            for k in flags:
                merged[d][k] = merged[d].get(k, False) or flags[k]
        for d in sorted(merged.keys()):
            dates_to_sync.append((d, merged[d]))
        log.info("Found %d distinct dates under Drive paths", len(dates_to_sync))
    elif iso_date:
        dates_to_sync.append(
            (
                iso_date,
                {"batting": True, "pitching": True, "rosters": True},
            )
        )
    else:
        log.error("Specify --all or --date YYYY-MM-DD")
        return 2

    summary_counts: dict[str, dict[str, int]] = {}
    row_reports: list[dict[str, Any]] = []

    def _work(item: tuple[str, dict[str, bool]]) -> tuple[str, dict[str, int], list[dict[str, Any]]]:
        d, flags = item
        c, reps = sync_date_from_drive(
            client=client,
            iso_date=d,
            stats_base=stats_base,
            rosters_base=rosters_base,
            bat_cols=bat_cols,
            pit_cols=pit_cols,
            ros_cols=ros_cols,
            bat_conflict=bat_conflict,
            pit_conflict=pit_conflict,
            ros_conflict=ros_conflict,
            do_batting=flags.get("batting", True),
            do_pitching=flags.get("pitching", True),
            do_rosters=flags.get("rosters", True),
            dry_run=dry_run,
        )
        return d, c, reps

    with ThreadPoolExecutor(max_workers=max(1, min(max_workers, 32))) as pool:
        futs = [pool.submit(_work, item) for item in dates_to_sync]
        for fut in as_completed(futs):
            d, c, reps = fut.result()
            summary_counts[d] = c
            row_reports.extend(reps)

    if not dry_run and summary_counts:
        backfill_stats_teams_from_rosters_rpc(client)

    # web snapshot from Drive
    week = 0
    payload = load_web_data_json(
        remote_path=web_remote or os.getenv("FANTASYXII_WEB_DATA_REMOTE", DEFAULT_WEB_DATA_REMOTE),
    )
    week = int(payload.get("meta", {}).get("week", 0))
    web_row: dict[str, Any] = {"week": week, "payload": payload}
    if not dry_run and week > 0:
        upsert_web_snapshot_row(client, web_row, web_conflict)
        log.info("Upserted web_snapshots week=%s", week)

    validation_reports: list[dict[str, Any]] = []
    if not no_validate and week > 0 and not dry_run:
        if validate_all_weeks:
            for w in sorted(MATCHUP_ISO_BOUNDS.keys()):
                validation_reports.append(validate_week_against_payload(w, payload, client))
        else:
            validation_reports.append(validate_week_against_payload(week, payload, client))

    reports_dir.mkdir(parents=True, exist_ok=True)
    stamp = date_cls.today().isoformat()
    json_path = reports_dir / f"sync_report_{stamp}.json"
    report_obj = {
        "sync_all": sync_all,
        "dates": summary_counts,
        "row_validation": row_reports,
        "weekly_validation": validation_reports,
        "web_week": week,
        "dry_run": dry_run,
    }
    json_path.write_text(json.dumps(report_obj, indent=2), encoding="utf-8")
    md_path = reports_dir / f"sync_report_{stamp}.md"
    lines = [
        f"# Supabase sync report ({stamp})",
        "",
        f"- dry_run: {dry_run}",
        f"- dates touched: {len(summary_counts)}",
        f"- web snapshot week: {week}",
        "",
        "## Weekly validation summary",
        "",
    ]
    for vr in validation_reports:
        lines.append(
            f"- week {vr.get('week')}: mismatches={vr.get('mismatch_count')} "
            f"matchups_checked={vr.get('matchups_checked')}"
        )
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    log.info("Wrote %s and %s", json_path, md_path)

    warn = any((vr.get("mismatch_count") or 0) > 0 for vr in validation_reports)
    if warn:
        log.warning("Validation reported category mismatches — review JSON report")
        return 0

    return 0


def main_cli(args) -> None:
    reports = Path(args.reports_dir).expanduser() if args.reports_dir else PROJECT_ROOT / "validation_reports"
    code = run(
        sync_all=args.all,
        iso_date=args.date,
        dry_run=args.dry_run,
        no_validate=args.no_validate,
        validate_all_weeks=args.validate_all_weeks,
        reports_dir=reports,
        stats_remote=args.stats_remote,
        rosters_remote=args.rosters_remote,
        web_remote=args.web_remote,
        max_workers=args.workers,
        env_file=getattr(args, "env_file", None),
        service_role_key_file=getattr(args, "service_role_key_file", None),
    )
    raise SystemExit(code)
