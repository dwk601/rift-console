# gptilt

Source of the `gptilt_*` tables: the HuggingFace dataset
[`gptilt/lol-esports-matches`](https://huggingface.co/datasets/gptilt/lol-esports-matches), a copy of
Leaguepedia esports data. Licence CC BY-SA 3.0 (Leaguepedia); attribution and share-alike apply to
anything redistributed (see the sample attribution file).

## Fetch

The public checkout includes no local inputs. Fetch and rebuild only in an authorized local data root.

- The default revision is defined in `c9data.sources.gptilt.tables.DEFAULT_REVISION`. Files are fetched from
  `huggingface.co/.../resolve/<revision>/<table>/<table>.parquet` with the project User-Agent.
- Raw files go to `raw/gptilt/` with a `_revision.json` marker (revision, sha256, bytes). A run reuses
  them when the revision and checksums match; `--force` downloads again.
- Outputs go to `processed/gptilt/`: three parquet tables and `_source.json` (revision, raw row counts,
  scope counts). Only these two subdirectories are written.

## Scope

1. Tournaments: year 2025 or 2026 and either league `LoL Champions Korea`, or a league in
   `First Stand`, `Mid-Season Invitational`, `World Championship` with region `International`.
2. Team filter: the LCK teams of a year are the casefolded, alphanumeric-only team names seen in that
   year's LCK tournaments (matches and games). LCK rows are kept whole; an international match or game
   is kept when at least one of its two teams is an LCK team of that year.
3. Tournaments are not team-filtered.

## Tables

| Table | Key | Content |
|---|---|---|
| `gptilt_tournaments` | `tournament_id` | Scoped tournaments. `tournament_id` equals Leaguepedia `OverviewPage`. |
| `gptilt_matches` | `match_id` | Matches with scores, winner (1 or 2), best-of, start time. `tournament` references `tournament_id`. |
| `gptilt_games` | `game_id` | One row per game: blue/red team, winner team name, patch (raw Leaguepedia form), `gamelength_seconds`, `riot_game_id`, 20 pick/ban columns. |

Type casts: raw columns are all strings; years, scores, game numbers and winners become integers,
dates become `date`, `datetime_utc` becomes a UTC timestamp, `gamelength` (`MM:SS`) becomes seconds.
Empty strings become NULL. The raw pick/ban lists become `picks_{blue,red}_{1..5}` and
`bans_{blue,red}_{1..5}` in draft-list order; the literal `None` (a missed ban) becomes NULL. The
patch stays in its raw form (`25.05`, `25.S1.1`); `c9data.patch` canonicalizes it when needed.
`gptilt_games.game_id` is the Leaguepedia `GameId` and `riot_game_id` the `RiotPlatformGameId`.
No player-level data is present in these tables.

## Invariants (always asserted)

Keys unique; schemas equal the TableSpecs; every game and match has a tournament row; every game's
match exists and agrees on the tournament; every tournament is in scope; every international row has an
LCK team; every patch parses; game winner is the blue or red team; `riot_game_id` set and unique; all
picks filled; match winner is 1 or 2.
