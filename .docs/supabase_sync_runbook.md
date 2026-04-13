# supabase-sync runbook (local only)

This command **mirrors** data that already lives on Google Drive into Supabase. It does **not** change how FantasyXII uploads to Drive.

## Prerequisites

1. **rclone** configured with the same remote your pipeline uses (default `mallitalytics:`).
2. **Python env** with FantasyXII installed: `pip install -e .` from `fantasyXII/`.
3. **Supabase**
   - `SUPABASE_URL`
   - `SUPABASE_SERVICE_ROLE_KEY` (required for OpenAPI introspection + upserts)

Add these to **`fantasyXII/.env`** or **`fantasyXII/.env.local`** (see `.env.example`).

If Supabase vars only exist in **MalliHub** (e.g. `MalliHub/.env.local`), either:

```bash
export FANTASYXII_ENV_FILE=/absolute/path/to/MalliHub/.env.local
python -m fantasyxii supabase-sync --all
```

or:

```bash
python -m fantasyxii supabase-sync --env-file /absolute/path/to/MalliHub/.env.local --all
```

**Service role vs anon:** MalliHub’s `.env.local` usually has **`SUPABASE_ANON_KEY`** only. **`supabase-sync` cannot use the anon key** — it needs the **`service_role`** secret from Supabase Dashboard → **Project Settings → API**.

Ways to supply it:

1. Add a line to the same file you pass as `--env-file` (or to `fantasyXII/.env.local`):

   `SUPABASE_SERVICE_ROLE_KEY=eyJ...`

2. Put only the JWT on the first line of a file and run:

   `python -m fantasyxii supabase-sync --env-file .../MalliHub/.env.local --service-role-key-file ~/.secrets/supabase_service_role.txt --all`

3. Or set `SUPABASE_SERVICE_ROLE_KEY_FILE` to that path.

Never commit the service role key or import it in client-side Next.js code.

## Commands

From the `fantasyXII/` directory (or any path if the package is installed):

```bash
# Full mirror: every date found under Drive daily_stats + daily_rosters remotes
python -m fantasyxii supabase-sync --all

# Single slate
python -m fantasyxii supabase-sync --date 2026-04-12

# Dry run: rclone + CSV validation only, no Supabase writes
python -m fantasyxii supabase-sync --all --dry-run

# Validate all 21 matchup weeks (slow)
python -m fantasyxii supabase-sync --all --validate-all-weeks
```

## Remote paths (override with flags or env)

Defaults match `export_web.py` / GitHub Actions:

- Stats: `FANTASYXII_DAILY_STATS_REMOTE_BASE` — default `mallitalytics:FantasyXII/data/processed/daily_stats`
- Rosters: `FANTASYXII_ROSTERS_REMOTE_BASE` — default `mallitalytics:FantasyXII/data/processed/daily_rosters`
- Web JSON: `FANTASYXII_WEB_DATA_REMOTE` — default `mallitalytics:FantasyXII/web_data.json`

CLI overrides: `--stats-remote`, `--rosters-remote`, `--web-remote`.

## Reports

Each run writes:

- `validation_reports/sync_report_YYYY-MM-DD.json`
- `validation_reports/sync_report_YYYY-MM-DD.md`

Row-level checks cover batting hit/TB consistency and pitching ERA/WHIP/K9 vs components (skipped when `IP` is 0).

Weekly validation (default: **only** `meta.week` from `web_data.json`) compares recomputed team category totals from Supabase rows + roster merge to the snapshot’s `matchups[].categories`. Mismatches are **warnings** only.

## MalliHub

The Next app reads `web_snapshots` and stat tables with the **anon** key. Ensure RLS policies allow `SELECT` for `anon` on those tables, or use a server-side role appropriate to your security model.
