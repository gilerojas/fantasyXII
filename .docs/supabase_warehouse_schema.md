# Supabase warehouse schema notes

The MalliHub app and the `fantasyxii supabase-sync` command expect these tables:

- `batting_stats`
- `pitching_stats`
- `rosters`
- `web_snapshots`

## How the sync discovers columns

`supabase-sync` calls the PostgREST OpenAPI document:

`GET {SUPABASE_URL}/rest/v1/` with `Accept: application/openapi+json`

This endpoint **requires the service role key** (anon keys return 401). The sync then maps Google Drive CSV headers onto whatever columns exist in your project.

## CSV → database column aliases

Drive exports use the FantasyXII `daily.py` column names (`AB`, `2B`, `K/9`, etc.). Common Supabase naming variants are supported:

| CSV header | Tries DB columns (first match wins) |
|------------|-------------------------------------|
| `2B` | `double_2b`, `doubles`, `b2`, `x2b` |
| `3B` | `triple_3b`, `triples`, `b3`, `x3b` |
| `1B` | `single_1b`, `singles`, `b1`, `x1b` |
| `K/9` | `k9`, `k_per_9` |
| `fantasy_team_abbrev` | `fantasy_team_abbrev`, `fantasy_team_abbr` |
| `team` (MLB team label) | `team`, `mlb_team` |

If a column is absent in Supabase, that field is skipped on upsert (for example, some projects omit fantasy-team columns on stat tables).

## Upsert conflict targets (override via env)

Defaults match typical unique constraints:

- `SUPABASE_BAT_CONFLICT` — default `date,espn_id`
- `SUPABASE_PIT_CONFLICT` — default `date,espn_id`
- `SUPABASE_ROSTER_CONFLICT` — default `date,espn_id,team_id`
- `SUPABASE_WEB_CONFLICT` — default `week`

## `web_snapshots`

Minimum required: `week` (int) and `payload` (jsonb). A `created_at` column is optional; MalliHub orders by `week` when reading.

## Roster join for validation

If batting/pitching rows lack fantasy-team columns in Supabase, weekly validation merges `rosters` on `(date, espn_id)` and uses `team_abbrev` as the fantasy team for aggregation.
