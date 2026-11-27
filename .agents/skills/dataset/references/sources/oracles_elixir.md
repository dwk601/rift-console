# Oracle's Elixir (`oracles_elixir`)

Match-level esports statistics by Tim Sevenhuysen (oracleselixir.com). This source gives the Oracle's Elixir ids
(`gameid`, `teamid`, `playerid`) that the core crosswalk uses as `team_key`, and per-game team and player stat lines.

**Terms are unclear.** The site states no explicit licence for the downloads; check with the author before any
redistribution. Raw files and derived tables stay in the gitignored data root; nothing from this source is committed.

## Fetch

The public checkout includes no local inputs. Fetch and rebuild only in an authorized local data root.

- Files: the 2025 and 2026 yearly CSVs from the public Drive folder linked on oracleselixir.com, fetched by Drive
  file id (`download.FILE_IDS`) with the project User-Agent. They are downloaded once and reused from
  `raw/oracles_elixir/`; the sha256, size, `last-modified` and fetch time are in `raw/oracles_elixir/_raw.json`.
  Later runs check the raw files against that record and fail on a mismatch (use `--refresh`).
- If the Drive folder or file ids change, update `FILE_IDS` (the folder lists `<year>_LoL_esports_match_data_from_OraclesElixir.csv`).
- Outputs: `processed/oracles_elixir/{oe_games,oe_game_teams,oe_game_players}.parquet` and `_source.json`
  (file sha256 and `last-modified`, dedupe statistics, row counts).

## Scope and normalization

1. Concatenate both files and drop repeated (`gameid`, `participantid`) rows. A repeat must be identical to the
   first copy; a differing repeat fails the run.
2. Keep rows whose own `year` is 2025 or 2026 (the 2025 file holds some 2026 rows and the 2026 file some 2025 and
   2027 rows, so the file year is not used) and either `league = 'LCK'`, or `league` in `FST`, `MSI`, `WLDs` for games
   where at least one team id is an LCK team id. LCK Challengers (`LCKC`) is excluded.
3. Every kept game must have exactly 12 rows: participants 1-10 (players) and 100/200 (blue/red team rows). Team
   columns are read from the team rows and player columns from the player rows. Game-level fields (league, year,
   split, playoffs, date, game number, patch, completeness) must agree across the 12 rows.

## Tables

| Table | Key | Content |
|---|---|---|
| `oe_games` | `game_id` | league, year, split, playoffs, UTC date, game number, raw and canonical patch, completeness flag, game length, blue/red/winner team ids |
| `oe_game_teams` | `game_id`, `side` | team id and name, win, bans and picks (champion names), team totals (kills, objectives, gold, vision, damage) and timed gold/xp/cs/kill states at 10/15/20/25 minutes |
| `oe_game_players` | `game_id`, `participant_id` | side, position, player id, in-game handle, team, champion, win, player stat lines and timed states |

Notes:
- `game_id` is the Oracle's Elixir `gameid`. For the scoped games it equals the Leaguepedia `RiotPlatformGameId`
  (checked by the core build, not here).
- Patch labels are Oracle's Elixir's zero-padded form (`15.01`); `patch` is the canonical `<major>.<minor>` (`15.1`).
- `date` is read as UTC. `data_complete` is false for games Oracle's Elixir marks `partial`.
- The raw `url` column is not read. Player rows keep only the in-game handle and the Oracle's Elixir ids (no personal fields).
- Empty or `None` cells are NULL.

## Validation

Invariants (always asserted): tables and columns equal the specs; keys unique; 12 rows per game; no orphan rows; only
scoped leagues and years; LCK team ids match the local source record, and an LCK team appears in every international game; no null or empty team
or player ids; winner, sides and team rows agree; no `Handle (Real Name)`-shaped handle; no repeated-row conflict in
the raw files.
