"""
Load league JSON and daily stat CSVs from Google Drive (rclone) with local fallbacks.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Any

import pandas as pd

from fantasyxii.config import DAILY_STATS_DIR, PROJECT_ROOT, setup_logging

log = setup_logging("remote_data")

DEFAULT_WEB_DATA_REMOTE = "mallitalytics:FantasyXII/web_data.json"
DEFAULT_STATS_REMOTE_BASE = "mallitalytics:FantasyXII/data/processed/daily_stats"


def _rclone_cat(remote_path: str, timeout: int = 180) -> bytes | None:
    try:
        proc = subprocess.run(
            ["rclone", "cat", remote_path],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            log.debug("rclone cat failed %s: %s", remote_path, proc.stderr.decode()[:200])
            return None
        return proc.stdout
    except FileNotFoundError:
        log.warning("rclone not found on PATH")
        return None
    except subprocess.TimeoutExpired:
        log.warning("rclone cat timeout: %s", remote_path)
        return None
    except OSError as e:
        log.warning("rclone cat error %s: %s", remote_path, e)
        return None


def load_web_data_json(
    *,
    remote_path: str | None = None,
    local_path: Path | None = None,
) -> dict[str, Any]:
    """
    Load web_data.json: env FANTASYXII_WEB_DATA_JSON, then rclone remote, then optional local file.
    """
    env_p = os.getenv("FANTASYXII_WEB_DATA_JSON")
    if env_p:
        p = Path(env_p).expanduser()
        if p.is_file():
            with open(p) as f:
                return json.load(f)

    if local_path and local_path.is_file():
        with open(local_path) as f:
            return json.load(f)

    remote = remote_path or os.getenv("FANTASYXII_WEB_DATA_REMOTE", DEFAULT_WEB_DATA_REMOTE)
    raw = _rclone_cat(remote)
    if raw:
        return json.loads(raw.decode("utf-8"))

    raise FileNotFoundError(
        "Could not load web_data.json (set FANTASYXII_WEB_DATA_JSON or configure rclone)."
    )


def sync_daily_stats_for_dates(
    dates: list[str],
    *,
    remote_base: str | None = None,
    local_root: Path | None = None,
    timeout_per_month: int = 600,
) -> bool:
    """
    Pull daily batting/pitching CSVs for the matchup window with ``rclone sync``.

    Only the distinct ``YYYY-MM`` folders that appear in ``dates`` are synced
    (e.g. ``…/daily_stats/2026-03/``, ``…/2026-04/``), into ``DAILY_STATS_DIR``.

    After this, :func:`load_daily_stats_for_dates` reads from disk and avoids
    per-file ``rclone cat`` calls.

    Returns True if every sync succeeded (or there was nothing to sync), False
    if ``rclone`` is missing or any sync failed.
    """
    if not dates:
        return True

    base = remote_base or os.getenv(
        "FANTASYXII_DAILY_STATS_REMOTE_BASE", DEFAULT_STATS_REMOTE_BASE
    )
    root = local_root or DAILY_STATS_DIR
    months = sorted({d[:7] for d in dates})
    root.mkdir(parents=True, exist_ok=True)

    for month in months:
        src = f"{base.rstrip('/')}/{month}"
        dest = root / month
        dest.mkdir(parents=True, exist_ok=True)
        log.info("rclone sync %s → %s", src, dest)
        try:
            proc = subprocess.run(
                [
                    "rclone",
                    "sync",
                    src,
                    str(dest),
                    "--fast-list",
                ],
                capture_output=True,
                timeout=timeout_per_month,
                check=False,
            )
        except FileNotFoundError:
            log.warning("rclone not on PATH; skipping daily_stats sync")
            return False
        except subprocess.TimeoutExpired:
            log.warning("rclone sync timeout for %s", month)
            return False
        except OSError as e:
            log.warning("rclone sync error for %s: %s", month, e)
            return False
        if proc.returncode != 0:
            err = proc.stderr.decode(errors="replace")[:500]
            log.warning("rclone sync failed for %s: %s", month, err)
            return False

    log.info("Synced %d daily_stats month folder(s) under %s", len(months), root)
    return True


def _rclone_lsf(remote_dir: str, timeout: int = 120) -> list[str]:
    try:
        proc = subprocess.run(
            ["rclone", "lsf", remote_dir],
            capture_output=True,
            timeout=timeout,
            check=False,
        )
        if proc.returncode != 0:
            return []
        return [ln.strip() for ln in proc.stdout.decode().splitlines() if ln.strip()]
    except (FileNotFoundError, subprocess.TimeoutExpired, OSError):
        return []


def _load_daily_side_csv(
    local_path: Path,
    filename: str,
    month: str,
    base: str,
    remote_names: set[str],
) -> pd.DataFrame:
    """Load one daily CSV from disk or rclone; empty if missing."""
    from io import StringIO

    if local_path.is_file():
        return pd.read_csv(local_path)
    if filename not in remote_names:
        return pd.DataFrame()
    raw = _rclone_cat(f"{base}/{month}/{filename}")
    if not raw:
        return pd.DataFrame()
    return pd.read_csv(StringIO(raw.decode("utf-8")))


def load_daily_stats_for_dates(
    dates: list[str],
    *,
    stats_remote_base: str | None = None,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Concatenate daily batting and pitching frames; each side loads independently per day."""
    if not dates:
        return pd.DataFrame(), pd.DataFrame()

    base = stats_remote_base or os.getenv(
        "FANTASYXII_DAILY_STATS_REMOTE_BASE", DEFAULT_STATS_REMOTE_BASE
    )

    by_month: dict[str, list[str]] = {}
    for d in dates:
        m = d[:7]
        by_month.setdefault(m, []).append(d)

    bats: list[pd.DataFrame] = []
    pits: list[pd.DataFrame] = []

    def _all_sides_local(month_folder: Path, day_list: list[str]) -> bool:
        for d in day_list:
            if not (month_folder / f"batting_{d}.csv").is_file():
                return False
            if not (month_folder / f"pitching_{d}.csv").is_file():
                return False
        return True

    for month, month_dates in by_month.items():
        local_dir = DAILY_STATS_DIR / month
        if _all_sides_local(local_dir, month_dates):
            remote_names: set[str] = set()
        else:
            remote_names = set(_rclone_lsf(f"{base}/{month}/"))

        for d in month_dates:
            bat_name = f"batting_{d}.csv"
            pit_name = f"pitching_{d}.csv"
            lb, lp = local_dir / bat_name, local_dir / pit_name
            b = _load_daily_side_csv(lb, bat_name, month, base, remote_names)
            p = _load_daily_side_csv(lp, pit_name, month, base, remote_names)
            if not b.empty and not p.empty:
                bats.append(b)
                pits.append(p)
            else:
                if not b.empty:
                    bats.append(b)
                if not p.empty:
                    pits.append(p)
                if b.empty and p.empty:
                    log.debug("No daily stats CSV for %s", d)
                else:
                    log.info(
                        "Partial stats for %s (bat %d rows, pit %d rows) — using available side(s)",
                        d,
                        len(b),
                        len(p),
                    )

    if not bats and not pits:
        return pd.DataFrame(), pd.DataFrame()
    bat_out = pd.concat(bats, ignore_index=True) if bats else pd.DataFrame()
    pit_out = pd.concat(pits, ignore_index=True) if pits else pd.DataFrame()
    return bat_out, pit_out


def default_local_web_data_path() -> Path:
    return PROJECT_ROOT / "web_data.json"
