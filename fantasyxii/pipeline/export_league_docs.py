"""
Export league reference material into `.docs/`:

  - README.md           — how to regenerate
  - league_overview.md  — settings snapshot
  - teams_and_rosters.md — every team + current roster
  - draft_recap.md      — snake/standard draft picks (if ESPN has draft data)
  - league_snapshot.json — same data as JSON for tooling

Requires a valid `.env` (ESPN credentials). Run:

    python -m fantasyxii league-docs
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fantasyxii.config import DOCS_DIR, setup_logging
from fantasyxii.espn_client import connect_to_league

log = setup_logging("export_league_docs")


def _escape_cell(s: Any) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def _md_table(headers: list[str], rows: list[list[Any]]) -> str:
    sep = "| " + " | ".join("---" for _ in headers) + " |"
    top = "| " + " | ".join(_escape_cell(h) for h in headers) + " |"
    body = "\n".join(
        "| " + " | ".join(_escape_cell(c) for c in row) + " |" for row in rows
    )
    return "\n".join([top, sep, body]) if rows else "\n".join([top, sep])


def _owner_label(team) -> str:
    owners = getattr(team, "owners", None) or []
    names: list[str] = []
    for o in owners:
        if isinstance(o, dict):
            dn = (o.get("displayName") or "").strip()
            if not dn:
                fn = (o.get("firstName") or "").strip()
                ln = (o.get("lastName") or "").strip()
                dn = f"{fn} {ln}".strip()
            if dn:
                names.append(dn)
        else:
            names.append(str(o))
    return ", ".join(names) if names else "—"


def _player_row(p) -> list[Any]:
    return [
        getattr(p, "name", ""),
        getattr(p, "position", ""),
        getattr(p, "lineupSlot", ""),
        getattr(p, "proTeam", ""),
        getattr(p, "acquisitionType", "") or "—",
        "yes" if getattr(p, "injured", False) else "",
        getattr(p, "playerId", ""),
    ]


def _team_dict(team, roster_rows: list[list[Any]]) -> dict[str, Any]:
    return {
        "team_id": team.team_id,
        "abbrev": team.team_abbrev,
        "name": team.team_name,
        "division": getattr(team, "division_name", "") or "",
        "owners": _owner_label(team),
        "record": f"{team.wins}-{team.losses}-{team.ties}",
        "standing_seed": getattr(team, "standing", None),
        "roster": [
            {
                "name": r[0],
                "position": r[1],
                "lineup_slot": r[2],
                "pro_team": r[3],
                "acquisition_type": r[4],
                "injured": bool(r[5]),
                "player_id": r[6],
            }
            for r in roster_rows
        ],
    }


def _draft_rows(league) -> tuple[list[list[Any]], list[dict[str, Any]]]:
    """Return (markdown rows, json picks)."""
    picks = getattr(league, "draft", None) or []
    n_teams = max(1, len(league.teams))
    md_rows: list[list[Any]] = []
    json_picks: list[dict[str, Any]] = []

    for i, pick in enumerate(picks, start=1):
        team = pick.team
        team_label = ""
        if team is not None:
            team_label = f"{team.team_name} ({team.team_abbrev})"
        rnd = pick.round_num
        rp = pick.round_pick
        overall = None
        if rnd is not None and rp is not None:
            overall = (rnd - 1) * n_teams + rp

        md_rows.append([
            overall if overall is not None else i,
            rnd,
            rp,
            team_label,
            pick.playerName or f"(id {pick.playerId})",
            pick.bid_amount if pick.bid_amount is not None else "—",
            pick.keeper_status if pick.keeper_status is not None else "",
        ])
        json_picks.append({
            "overall": overall if overall is not None else i,
            "round": rnd,
            "round_pick": rp,
            "team_abbrev": team.team_abbrev if team else None,
            "team_name": team.team_name if team else None,
            "player_name": pick.playerName,
            "player_id": pick.playerId,
            "bid_amount": pick.bid_amount,
            "keeper": pick.keeper_status,
        })
    return md_rows, json_picks


def build_snapshot(league) -> dict[str, Any]:
    teams_out: list[dict[str, Any]] = []
    for team in league.teams:
        roster_rows = [_player_row(p) for p in team.roster]
        teams_out.append(_team_dict(team, roster_rows))

    _, draft_json = _draft_rows(league)

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "league_id": str(league.league_id),
        "year": league.year,
        "league_name": getattr(league.settings, "name", "") or "",
        "scoring_type": getattr(league, "scoring_type", "") or "",
        "current_matchup_period": getattr(league, "currentMatchupPeriod", None),
        "teams": teams_out,
        "draft_picks": draft_json,
    }


def write_docs(out_dir: Path | None = None) -> Path:
    out_dir = out_dir or DOCS_DIR
    out_dir.mkdir(parents=True, exist_ok=True)

    league = connect_to_league()
    snap = build_snapshot(league)

    # JSON
    json_path = out_dir / "league_snapshot.json"
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(snap, f, indent=2, ensure_ascii=False)
    log.info("Wrote %s", json_path)

    # Overview
    overview = "\n".join([
        "# League overview",
        "",
        f"*Generated: {snap['exported_at']}*",
        "",
        f"- **League:** {snap['league_name']}",
        f"- **ESPN league ID:** {snap['league_id']}",
        f"- **Season:** {snap['year']}",
        f"- **Scoring:** {snap['scoring_type']}",
        f"- **Current matchup period:** {snap['current_matchup_period']}",
        f"- **Teams:** {len(snap['teams'])}",
        "",
    ])
    (out_dir / "league_overview.md").write_text(overview, encoding="utf-8")

    # Rosters (one big doc)
    parts = ["# Teams & current rosters", "", f"*Season {snap['year']} — as of export.*", ""]
    headers = ["Player", "Pos", "Slot", "MLB team", "Acq.", "Inj?", "ESPN id"]

    for t in snap["teams"]:
        parts.append(f"## {t['name']} (`{t['abbrev']}`)")
        parts.append("")
        parts.append(f"- **Owners:** {t['owners']}")
        parts.append(f"- **Record:** {t['record']} · seed {t['standing_seed']}")
        if t.get("division"):
            parts.append(f"- **Division:** {t['division']}")
        parts.append("")
        rows = [
            [r["name"], r["position"], r["lineup_slot"], r["pro_team"],
             r["acquisition_type"], "yes" if r["injured"] else "", r["player_id"]]
            for r in t["roster"]
        ]
        parts.append(_md_table(headers, rows))
        parts.append("")

    (out_dir / "teams_and_rosters.md").write_text("\n".join(parts), encoding="utf-8")
    log.info("Wrote teams_and_rosters.md")

    # Draft
    draft_intro = [
        "# Draft recap",
        "",
        f"*Season {snap['year']}.*",
        "",
    ]
    if not snap["draft_picks"]:
        draft_intro.append(
            "No draft picks were returned by ESPN. Common reasons:\n"
            "- The league has not drafted yet.\n"
            "- ESPN has not published `draftDetail` for this league/year.\n"
            "- Re-run this command after the draft completes.\n"
        )
        (out_dir / "draft_recap.md").write_text("\n".join(draft_intro), encoding="utf-8")
    else:
        hdr = ["Overall", "Round", "Pick", "Fantasy team", "Player", "Bid", "Keeper"]
        md_draft: list[list[Any]] = []
        for p in snap["draft_picks"]:
            tname, tabb = p.get("team_name") or "", p.get("team_abbrev") or ""
            team_cell = f"{tname} ({tabb})" if tname or tabb else "—"
            pname = p.get("player_name") or f"(id {p.get('player_id')})"
            bid = p.get("bid_amount")
            bid_cell = bid if bid is not None else "—"
            k = p.get("keeper")
            k_cell = k if k is not None and k != "" else ""
            md_draft.append([
                p.get("overall"),
                p.get("round"),
                p.get("round_pick"),
                team_cell,
                pname,
                bid_cell,
                k_cell,
            ])
        body = "\n".join(draft_intro) + "\n" + _md_table(hdr, md_draft) + "\n"
        (out_dir / "draft_recap.md").write_text(body, encoding="utf-8")
    log.info("Wrote draft_recap.md")

    # Pointer README (static instructions; also refreshed)
    readme = out_dir / "README.md"
    readme.write_text(
        "# `.docs` — league reference\n\n"
        "Markdown + JSON snapshots of your ESPN league (teams, rosters, draft when available).\n\n"
        "**Regenerate** (from project root, with `.env` configured):\n\n"
        "```bash\n"
        "python -m fantasyxii league-docs\n"
        "```\n\n"
        "Files:\n\n"
        "| File | Contents |\n"
        "| --- | --- |\n"
        "| `league_overview.md` | Name, ID, season, scoring |\n"
        "| `teams_and_rosters.md` | Every roster |\n"
        "| `draft_recap.md` | Draft board (if ESPN exposes it) |\n"
        "| `league_snapshot.json` | Same data, machine-readable |\n",
        encoding="utf-8",
    )

    print(f"League docs exported to: {out_dir.resolve()}")
    return out_dir


def main(out_dir: str | None = None) -> None:
    write_docs(Path(out_dir) if out_dir else None)


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="Export league docs to .docs/")
    p.add_argument("--out", type=str, default=None, help="Output directory (default: .docs)")
    args = p.parse_args()
    main(out_dir=args.out)
