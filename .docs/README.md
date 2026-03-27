# `.docs` — league reference

Markdown + JSON snapshots of your ESPN league (teams, rosters, draft when available).

**Regenerate** (from project root, with `.env` configured):

```bash
python -m fantasyxii league-docs
```

Files:

| File | Contents |
| --- | --- |
| `league_overview.md` | Name, ID, season, scoring |
| `teams_and_rosters.md` | Every roster |
| `draft_recap.md` | Draft board (if ESPN exposes it) |
| `league_snapshot.json` | Same data, machine-readable |
| `spring_training_summary.md` | ST report (Markdown) — run `fantasyxii spring-training` |
| `spring_training_report.html` | ST report (shareable, Mallitalytics-styled) — optional `mallitalytics_logo.png` here |
| `github_workflows.md` | **GitHub Actions overview:** three workflows, flow diagram, timeline, backfill flags |
| `github_actions.md` | **CI reference:** secrets, crons, outputs, FantasyX parity table, local Git tips |
| `fantasyx_to_fantasyxii.md` | **FantasyX → FantasyXII:** what stayed the same, what changed, checklist for the next league |

**Viewing `spring_training_report.html`:** In Cursor/VS Code the file opens as **source code**. To see the **formatted report**, either run `fantasyxii spring-training --open`, or right‑click the file in Finder → **Open With** → Chrome/Safari, or drag the file into a browser window.
