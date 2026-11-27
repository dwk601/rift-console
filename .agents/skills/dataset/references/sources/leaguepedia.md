# Leaguepedia (`leaguepedia`)

Source: the Cargo API of lol.fandom.com. Text is CC BY-SA 3.0 (attribution and share-alike apply to the derived tables and any local sample exports).
Script: `scripts/fetch_leaguepedia.py` (`--offline` replays the cache, `--refresh` clears cached pages first).
Code: `src/c9data/sources/leaguepedia/`. Output: `$C9_DATA_DIR/processed/leaguepedia/*.parquet` plus `_source.json`.

## Scope

Tournaments of 2025 and 2026 in the league `LoL Champions Korea`, plus `First Stand`, `Mid-Season Invitational` and `World Championship` with region `International`.
Matches and games are kept when at least one team is an LCK team of that tournament's year. LCK teams are the team names (casefolded, alphanumeric only) seen in that year's LCK tournaments.
Player rows and draft rows are kept for the kept games.

## Fetching

- One process at a time (non-blocking lock `cache/leaguepedia/.lock`), at least 3 s between requests across processes (`.last_request` timestamp), every response cached on disk by query.
- `ratelimited` backs off 30 s times the attempt number, up to 5 tries. Any other API error is fatal and never cached.
- Global paging per table (join to `Tournaments`), 500 rows per page, `order_by` a unique key, offset paging. Paged rows must equal the aggregate `COUNT(*)`.
- Validation checks a cold-run request budget; rate limiting can add retries.
- Every field is aliased, HTML entities are unescaped, `__precision` keys are dropped, empty strings become NULL, `None` champions become NULL.

## Field allow-lists

Only the fields in `fields.py` are requested. Never requested: `Link`, `StatsPage`, `Team1Players`, `Team2Players`, `Casters*`, `MVP`, `InterviewWith`, `Player1`, `Player2` and the tables `Players`, `MatchScheduleGame`, `TournamentRosters`. Player pages are never requested.

## Tables

| Table | Key | Content |
|---|---|---|
| `lp_tournaments` | `overview_page` | scoped tournaments |
| `lp_matches` | `match_id` | scoped matches, patch normalised |
| `lp_games` | `game_id` | scoreboard games, `patch_canonical`, `patch_major`, `patch_minor` |
| `lp_game_players` | `unique_line` | ten in-game handles per game (`name` is a `person_handle` column) |
| `lp_draft_actions` | `game_id, side, action, slot` | 10 bans and 10 picks per game; missed bans are NULL; `side` is the `lp_games` side (1 = `team1` = blue, 2 = red), `pb_team_number` is the pick/ban table's own team order; picks carry the draft role |

`patch_canonical` follows the project rule (`25.S1.2` and `25.05` become `15.2` and `15.5`) and equals Leaguepedia's `LegacyPatch` on every game.

## Known quirks

- Pick/ban rows without a scoreboard game are recorded locally in `_source.json` and excluded from `lp_draft_actions`.
- `lp_games.team1` is the blue side and `lp_game_players.side` uses the same numbering. The pick/ban table's Team1/Team2 order is a different order: it can differ from the scoreboard's, so `lp_draft_actions.side` is mapped to the scoreboard's team1/team2 by team name (casefolded, alphanumeric only), then by pick set when names differ or contradict. `validate` asserts, per game and side, that draft picks equal `lp_games.team{side}_picks` and the champions in `lp_game_players`. `lp_draft_actions.team` is the `lp_games` team name for that side.
- Team names are not unique across languages or years; join on game keys, not names.
