# GRID (League of Legends, LCK 2025)

**Proprietary.** The GRID starter data is licensed only for building a hackathon project during the
hackathon. Nothing from it (feeds, meta tables, ids, excerpts, derived tables) is committed to this
repository. The public checkout has no GRID clone, data, or coverage report. `make clean-grid` removes GRID
from the managed local outputs, not from the separate clone or other copies.

## What is pulled

- A sparse, blobless, depth-1 clone of the starter repository at `$STL_DATA_DIR` (outside every project
  tree). Checked out: the markdown docs, `lol/series.csv`, `meta/*.csv`, and the feed file of every series
  whose `event` starts with `LCK - `. An existing, wider clone is never narrowed.
- Feeds are streamed with `zstandard.open(..., "rt")` and are never decompressed to disk.
- `scripts/fetch_grid.py` normalises them to `processed/grid/*.parquet` and writes
  `processed/grid/_source.json` (clone HEAD, counts, normalise time). `--offline` uses the clone as is.

Only LCK series are selected. Derive the coverage of an authorized build from its current local inputs.

## Tables

| Table | Grain | Key |
|---|---|---|
| `grid_series` | one LCK series | series |
| `grid_games` | one game of the final series state, with `finished`, `series_valid`, `n_players_with_character` | game |
| `grid_game_teams` | team box score (kills, deaths, assists, structures, gold, damage, vision) | game, team |
| `grid_game_players` | players that have a character; names stripped; in-game handles only | game, player |
| `grid_draft_actions` | pick/ban by LIFO replay with undo (timestamps are minute-granular) | game, sequence |
| `grid_kill_events` | `player-/team-/game-killed-player`, clock, positions, assist ids (comma-joined) | event |
| `grid_objective_events` | `category = slay` (typed slays) or `plate` (turret plates) | event |
| `grid_structure_events` | `{player,team}-destroyed-{tower,fortifier,base}` | event |

Never extracted: `externalLinks` (`RIOT_PUUID`, `LOL_LIVE`), real names, anything personal.

## Extraction rules

- A feed is split into sessions at `grid-started-feed`. The box score comes only from the last event with
  `includesFullState` and a `seriesState` in each session; each game belongs to its session.
- Draft: replay `team-picked/banned-character`, undo with `team-!picked/!banned-character` (LIFO). The
  result must equal the final `draftActions`. A restarted draft creates a new game id; the abandoned
  game is absent from the final state.
- Events whose game id is absent from the final state are dropped and counted.
- Every `!` event in an extracted family other than pick/ban is an error. `player-!purchased-item` is
  outside the extracted families and is only counted.
- Kills: per player the kill events equal the final `kills`; per team, player plus team events equal
  the final team `kills`.
- Objectives: generic `slayDragon` is dropped (the typed drake and elder events carry the type).
  Turret plates are the union of `player-completed-destroyTurretPlate*` and
  `team-completed-destroyTurretPlate*` (neither prefix alone is complete). Per (game, team, type), slay
  rows and plate rows each equal the final `completionCount`.
- Structures: rows equal the final `structuresDestroyed`; the duplicate `*-completed-destroy{Tower,
  Fortifier,Nexus}` events are dropped.
- An extracted event whose partial state does not contain exactly one game with an id and a clock is an
  error. No sequence-contiguity is assumed (`sequenceNumber` has gaps).
- Known-bad games are flagged by rule, never listed: `finished = false`, players with a character not
  equal to 10, `series_valid = false`.

## Validation (`validate.py --source grid`)

Invariants: game set and (game, player, character) set equal `meta/games.csv` and `meta/rosters.csv`
for the LCK series; winner, patch, finished and session validity equal meta; every LCK file listed in
`series.csv` exists; no `*.jsonl` anywhere under the data root or the clone; no personal or
`externalLinks`/PUUID columns; normalise under 90 s; the processed data was built from the current clone
HEAD; and the extraction properties above, re-checked live by streaming every feed again.
