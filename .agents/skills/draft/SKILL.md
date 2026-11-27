---
name: draft
description: Pro draft domain, covering pick/ban order, hard fearless series rules, draft data (lp_draft_actions, grid_draft_actions, oe_game_teams picks/bans), champion identity, and the draft-management feature. Use for "draft", "pick", "ban", "pick/ban", "fearless", "draft order", "champion pool", "draft board", "first pick". Not for map, objective or timeline scouting (macro-scouting) or pipeline changes (dataset).
---

# Draft

## Order (20 actions)

| Steps | Phase | Sides |
|---|---|---|
| 1-6 | ban 1 | B R B R B R |
| 7-12 | pick 1 | B R R B B R |
| 13-16 | ban 2 | R B R B |
| 17-20 | pick 2 | R B B R |

## Rules

- **Hard fearless per match (series).** A champion that either team picked in an earlier game of the match cannot
  be picked again. Bans do not carry over. Scope this to `match_id` (Leaguepedia) or `series_id` (GRID), never to a
  team.
- A missed ban is a NULL champion. It is still a step in the order.

## Data pitfalls

- In `lp_draft_actions`, `slot` is a 1-5 ordinal per (side, action), **not** the global step: derive the step
  from the order table above. `side` is 1/2 from `lp_games` (1 = blue). `pb_team_number` uses Leaguepedia's
  pick/ban order and can differ from scoreboard side. `role` is set on picks only.
- When GRID is available in an authorized local build, `grid_draft_actions.sequence_number` is the global
  step and undo is already replayed. Its
  timestamps are minute-granular, so do not derive per-pick timing from them.
- `oe_game_teams.pick1..5` / `ban1..5` are champion names in Oracle's Elixir order, not draft steps.
- Resolve champion names to `champion_id` through `core_champion_aliases`. Use `core_champions` for display names.
  GRID roles are empty, so take roles from `lp_draft_actions` or `core_game_participants`.

## Verify

Synthetic engine check: `go test ./internal/draft`. No local dataset is needed.

App: `verify/features/draft-management.md`.
