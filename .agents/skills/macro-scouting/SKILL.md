---
name: macro-scouting
description: Macro scouting of pro teams, covering objectives (drakes, grubs, herald, baron, atakhan, plates), structures, kills with map positions, gold/xp/cs snapshots at 10/15/20/25 minutes, team tendencies across games. Use for "scouting", "macro", "objective control", "timeline", "map events", "team tendencies", "opponent report". Not for picks or bans (draft) or pipeline changes (dataset).
---

# Macro scouting

## Coverage (choose the source by what the question needs)

| Need | Local source |
|---|---|
| Event timing and x/y position | `grid_kill_events`, `grid_objective_events`, `grid_structure_events`, filtered to `v_grid_games_clean` when GRID is available |
| Per-game team or player totals, firsts, and 10/15/20/25 snapshots | `oe_game_teams`, `oe_game_players` |
| Who and when, joined across sources | `core_games`, `core_teams`, `core_game_participants` |

Use the current build to determine coverage. If event-level data is unavailable, say so rather than substituting
zero or falling back silently.

## Pitfalls

- `objective_type` values are GRID verbs such as `slayVoidGrub`, `slayRuinousAtakhan` and `destroyTurretPlateBot`.
  Generic `slayDragon` was dropped, so count drakes from the typed values. Plates are `category = 'plate'`.
- GRID `team_id` and `player_id` are GRID ids. Map them through `core_team_aliases` (`source='grid'`,
  `alias_kind='id'`) and `core_game_participants.grid_player_id`.
- Use `clock_seconds` for in-game time. `occurred_at` is wall-clock time.
- `oe_games.data_complete = false` marks partial Oracle's Elixir rows. Exclude or flag them before averaging.
- Scout by `team_key` across years. The same organization can appear under several names.

## Verify

App: `verify/features/macro-scouting.md`. Data: `make validate`.
