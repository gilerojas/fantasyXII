"""
ESPN fantasy roster → MLB Stats API player ID (same pattern as FantasyX / `mlb_player_mapper`).

Uses cache key ``"{player_name}|{team_abbrev}"`` plus ``"espn:{espn_id}"`` for reuse across tools.
When exact normalized name match fails on the MLB 40-man roster, optional fuzzy matching
(``difflib``) is used — useful for suffixes, accents, or minor ESPN/MLB spelling differences.
"""

from __future__ import annotations

import json
import unicodedata
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Any

import requests

from fantasyxii.config import MLB_ID_CACHE_FILE, TEAM_ABBR_FILE

MLB_API_TEAMS = "https://statsapi.mlb.com/api/v1/teams?sportId=1"
MLB_ROSTER_API = "https://statsapi.mlb.com/api/v1/teams/{team_id}/roster?rosterType=fullRoster"
# Prospects / non-40-man players are not on team roster feeds; search still returns MLB player id.
MLB_PEOPLE_SEARCH = "https://statsapi.mlb.com/api/v1/people/search"

# ESPN abbreviations that differ from MLB Stats API ``abbreviation`` keys.
ESPN_TO_MLB_ABBR: dict[str, str] = {
    "Ari": "AZ",
    "Oak": "ATH",
    "ChW": "CWS",
    "WSH": "WSH",
    "WAS": "WSH",
    "KCR": "KC",
    "SFG": "SF",
    "TBR": "TB",
    "SDP": "SD",
}


def normalize_player_name(name: str) -> str:
    """ASCII-folded lowercase name for comparisons (shared with FantasyX)."""
    return (
        unicodedata.normalize("NFKD", name or "")
        .encode("ASCII", "ignore")
        .decode("utf-8")
        .lower()
    )


def _normalize(name: str) -> str:
    return normalize_player_name(name)


def _espn_cache_key(espn_id: int) -> str:
    return f"espn:{espn_id}"


def _load_cache() -> dict[str, Any]:
    if MLB_ID_CACHE_FILE.exists():
        with open(MLB_ID_CACHE_FILE) as f:
            return json.load(f)
    return {}


def _save_cache(cache: dict[str, Any]) -> None:
    MLB_ID_CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(MLB_ID_CACHE_FILE, "w") as f:
        json.dump(cache, f, indent=2)


def _team_abbr_to_id() -> dict[str, int]:
    if TEAM_ABBR_FILE.exists():
        with open(TEAM_ABBR_FILE) as f:
            return json.load(f)

    abbr_map = {
        t["abbreviation"]: t["id"]
        for t in requests.get(MLB_API_TEAMS).json().get("teams", [])
    }
    TEAM_ABBR_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(TEAM_ABBR_FILE, "w") as f:
        json.dump(abbr_map, f, indent=2)
    return abbr_map


def _mlb_team_id_for_espn_abbrev(team_abbrev: str) -> int | None:
    raw = (team_abbrev or "").strip()
    if not raw:
        return None
    mapped = ESPN_TO_MLB_ABBR.get(raw, raw)
    return _team_abbr_to_id().get(mapped.upper())


def _roster_entries(team_id: int) -> list[dict[str, Any]]:
    return requests.get(MLB_ROSTER_API.format(team_id=team_id), timeout=60).json().get("roster", [])


def _match_exact(roster: list[dict[str, Any]], player_name: str) -> int | None:
    target = _normalize(player_name)
    for p in roster:
        fn = p.get("person", {}).get("fullName", "")
        if _normalize(fn) == target:
            return int(p["person"]["id"])
    return None


def _match_fuzzy(
    roster: list[dict[str, Any]],
    player_name: str,
    min_ratio: float,
) -> tuple[int | None, float]:
    target = _normalize(player_name)
    best_id: int | None = None
    best_r = 0.0
    for p in roster:
        fn = p.get("person", {}).get("fullName", "")
        r = SequenceMatcher(None, target, _normalize(fn)).ratio()
        if r > best_r:
            best_r = r
            best_id = int(p["person"]["id"])
    if best_id is not None and best_r >= min_ratio:
        return best_id, best_r
    return None, best_r


def get_mlb_id(player_name: str, team_abbrev: str) -> int | None:
    """Resolve ESPN player name + pro team to MLB ID (exact match on 40-man roster, cached)."""
    mid, _method = resolve_player_to_mlb_id(
        player_name,
        team_abbrev,
        espn_id=None,
        fuzzy=False,
    )
    return mid


def resolve_player_to_mlb_id(
    player_name: str,
    team_abbrev: str,
    espn_id: int | None = None,
    *,
    fuzzy: bool = True,
    fuzzy_min_ratio: float = 0.88,
) -> tuple[int | None, str]:
    """
    Resolve one player. Returns ``(mlb_id, method)`` where method is:
    ``cache_espn``, ``cache_name``, ``exact``, ``fuzzy``, ``none``.
    """
    cache = _load_cache()
    if espn_id is not None:
        ek = _espn_cache_key(int(espn_id))
        if ek in cache:
            return int(cache[ek]), "cache_espn"

    key = f"{player_name}|{team_abbrev}"
    if key in cache:
        mid = int(cache[key])
        if espn_id is not None:
            cache[_espn_cache_key(int(espn_id))] = mid
            _save_cache(cache)
        return mid, "cache_name"

    team_id = _mlb_team_id_for_espn_abbrev(team_abbrev)
    if not team_id:
        return None, "none"

    roster = _roster_entries(team_id)
    mid = _match_exact(roster, player_name)
    if mid is not None:
        cache[key] = mid
        if espn_id is not None:
            cache[_espn_cache_key(int(espn_id))] = mid
        _save_cache(cache)
        return mid, "exact"

    if fuzzy:
        mid, ratio = _match_fuzzy(roster, player_name, fuzzy_min_ratio)
        if mid is not None:
            cache[key] = mid
            if espn_id is not None:
                cache[_espn_cache_key(int(espn_id))] = mid
            _save_cache(cache)
            return mid, "fuzzy"

    return None, "none"


def resolve_fantasy_roster_batch(
    players: list[dict[str, Any]],
    *,
    fuzzy: bool = True,
    fuzzy_min_ratio: float = 0.88,
) -> list[dict[str, Any]]:
    """
    Resolve many roster rows with **one MLB roster fetch per pro team** (fast).

    Each input dict should include at least: ``name``, ``pro_team``, ``player_id`` (ESPN).
    Extra keys (e.g. ``fantasy_team``, ``team_abbrev``) are preserved.

    Output rows add: ``mlb_id`` (int | None), ``resolve_method`` (str).
    """
    SKIP_TEAMS = {"", "FA", "FA ", "N/A", "—"}

    # Group indices by ESPN team abbrev
    by_team: dict[str, list[int]] = defaultdict(list)
    for i, p in enumerate(players):
        team = (p.get("pro_team") or "").strip()
        if team in SKIP_TEAMS:
            continue
        by_team[team].append(i)

    # Fetch each MLB roster once
    roster_cache: dict[str, list[dict[str, Any]]] = {}
    for team_abbrev in by_team:
        tid = _mlb_team_id_for_espn_abbrev(team_abbrev)
        if tid:
            roster_cache[team_abbrev] = _roster_entries(tid)
        else:
            roster_cache[team_abbrev] = []

    out: list[dict[str, Any]] = []
    cache = _load_cache()
    dirty = False

    for i, p in enumerate(players):
        row = dict(p)
        name = (p.get("name") or "").strip()
        team = (p.get("pro_team") or "").strip()
        espn_raw = p.get("player_id")
        try:
            espn_id = int(espn_raw) if espn_raw is not None else None
        except (TypeError, ValueError):
            espn_id = None

        if team in SKIP_TEAMS or not name:
            row["mlb_id"] = None
            row["resolve_method"] = "skipped_no_team"
            out.append(row)
            continue

        if espn_id is not None:
            ek = _espn_cache_key(espn_id)
            if ek in cache:
                row["mlb_id"] = int(cache[ek])
                row["resolve_method"] = "cache_espn"
                out.append(row)
                continue

        key = f"{name}|{team}"
        if key in cache:
            mid = int(cache[key])
            row["mlb_id"] = mid
            row["resolve_method"] = "cache_name"
            if espn_id is not None:
                cache[ek] = mid
                dirty = True
            out.append(row)
            continue

        roster = roster_cache.get(team, [])
        mid = _match_exact(roster, name)
        method = "exact"
        if mid is None and fuzzy:
            mid, _ratio = _match_fuzzy(roster, name, fuzzy_min_ratio)
            method = "fuzzy" if mid is not None else "none"
        if mid is None:
            row["mlb_id"] = None
            row["resolve_method"] = "none"
            out.append(row)
            continue

        cache[key] = mid
        if espn_id is not None:
            cache[_espn_cache_key(espn_id)] = mid
        dirty = True
        row["mlb_id"] = mid
        row["resolve_method"] = method
        out.append(row)

    if dirty:
        _save_cache(cache)

    return out


def resolve_via_mlb_people_search(
    player_name: str,
    *,
    min_ratio: float = 0.90,
) -> int | None:
    """
    Fallback when the player is not on the 40-man roster (e.g. recent draftee / minor-league only).

    Uses ``GET /api/v1/people/search?names={lastName}`` and picks the best ``fullName`` fuzzy match.
    """
    tokens = (player_name or "").strip().split()
    if len(tokens) < 2:
        return None
    last = tokens[-1]
    if len(last) < 2:
        return None
    try:
        r = requests.get(
            MLB_PEOPLE_SEARCH,
            params={"names": last},
            timeout=45,
        )
        r.raise_for_status()
    except OSError:
        return None
    people = r.json().get("people") or []
    if not people:
        return None
    tgt = _normalize(player_name)
    best_id: int | None = None
    best_r = 0.0
    for p in people:
        fn = p.get("fullName") or ""
        ratio = SequenceMatcher(None, tgt, _normalize(fn)).ratio()
        if ratio > best_r:
            best_r = ratio
            best_id = int(p["id"])
    if best_id is not None and best_r >= min_ratio:
        return best_id
    return None


def apply_people_search_fallback(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """
    For rows still ``resolve_method == \"none\"``, try :func:`resolve_via_mlb_people_search`
    and update cache (``name|team`` + ``espn:{id}``).
    """
    cache = _load_cache()
    dirty = False
    out: list[dict[str, Any]] = []
    for row in rows:
        if row.get("mlb_id") is not None:
            out.append(row)
            continue
        if row.get("resolve_method") == "skipped_no_team":
            out.append(row)
            continue
        name = (row.get("name") or "").strip()
        team = (row.get("pro_team") or "").strip()
        espn_raw = row.get("player_id")
        try:
            espn_id = int(espn_raw) if espn_raw is not None else None
        except (TypeError, ValueError):
            espn_id = None

        mid = resolve_via_mlb_people_search(name)
        if mid is None:
            out.append(row)
            continue

        key = f"{name}|{team}"
        cache[key] = mid
        if espn_id is not None:
            cache[_espn_cache_key(espn_id)] = mid
        dirty = True
        r2 = dict(row)
        r2["mlb_id"] = mid
        r2["resolve_method"] = "people_search"
        out.append(r2)

    if dirty:
        _save_cache(cache)
    return out


def registry_fuzzy_match_mlb_id(
    player_name: str,
    mlb_id_to_name: dict[int, str],
    *,
    min_ratio: float = 0.94,
) -> tuple[int | None, float]:
    """
    Last-resort: match ``player_name`` to the closest ``fullName`` in the Mallitalytics
    ``players_registry`` (whole league). Use a **high** min_ratio to avoid wrong players.
    """
    if not player_name or not mlb_id_to_name:
        return None, 0.0
    target = _normalize(player_name)
    best_id: int | None = None
    best_r = 0.0
    for mid, fn in mlb_id_to_name.items():
        r = SequenceMatcher(None, target, _normalize(fn)).ratio()
        if r > best_r:
            best_r = r
            best_id = int(mid)
    if best_id is not None and best_r >= min_ratio:
        return best_id, best_r
    return None, best_r
