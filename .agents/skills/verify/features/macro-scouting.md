# Macro scouting

**Reach:** at the printed Rift Console URL, open `/#/scouting` (Scouting) for team reports, `/#/compare` (Head to Head)
to compare two LCK teams, or `/#/league` (League Overview) for league reports. The same-origin endpoints are
`GET /api/v1/macro?teamKey=…`, `GET /api/v1/h2h` and `GET /api/v1/league`.

**Drive (Playwright):** select an opponent team, then open its scouting view. Selectors are TBD.

**End state that proves it works:**
- The team is resolved by `team_key`. Games played under an older or other-language team name are included (cross-check
  `core_team_aliases`).
- Figures for a synthetic game match its source rows (`oe_game_teams` snapshots, or synthetic events for a game
  included in `v_grid_games_clean`).
- When no eligible events are available, the view states that event-level data is unavailable instead of showing
  empty or zero values.
- After `make clean-grid` and an ETL reload, the view still loads from Oracle's Elixir and Leaguepedia data.

**Critical invariants:**
- Per (game, team, objective type), the counted GRID slays equal the final `completionCount` (asserted by
  `validate.py --source grid` today): candidate for a property test or TLA+ model.
- No GRID-derived row survives `make clean-grid` plus an ETL reload in Postgres: candidate for a property test or
  TLA+ model.

**Synthetic checks:** `uv run pytest -q tests/core/test_duck_validate.py`, `go test ./internal/reportapi`, and
`npm --prefix web test -- scouting.test.tsx compare.test.tsx league.test.tsx`.
