# Rift Console

Rift Console is a League of Legends scouting and draft-planning tool built for the Cloud9 x JetBrains “Sky's The Limit”
2026 hackathon. It covers LCK 2025–2026 and games involving LCK teams at First Stand, MSI and Worlds. The Python
pipeline normalizes source data into Parquet and builds a DuckDB catalog. The ETL loads that snapshot into PostgreSQL,
which the Go API and Solid web UI use for scouting reports and draft planning.

## Screens

| Screen | Route | Purpose |
|---|---|---|
| Draft Room | `/#/draft` | Set up or resume a series and follow its 20-step draft, with What-if without saving |
| Player Brief | `/#/brief` | Review lane opponents, recorded bans and the champion pool for a saved series; TV mode presents it |
| Scouting | `/#/scouting` | Scout one team: game snapshots, objectives, structures and player results |
| Head to Head | `/#/compare` | Compare two LCK teams over a shared window, against all of their opponents |
| Plans & Pools | `/#/plans` | Prepare per-game picks, bans and win conditions; manage champion pool tiers |
| League Overview | `/#/league` | Filter results, series records and draft trends by stage or patch |
| Feature Map | `/#/features` | Optional guided tour of the screens above, off by default |

The Feature Map is enabled only by `VITE_DEMO_FEATURES=true` for `make build` or `make dev-ui`, or by `--feature-map`
for `scripts/build_image.py`. Any other `VITE_DEMO_FEATURES` value fails the build.

## Run locally

Use a Unix system with Go 1.25+, Node.js 22.12+ and npm, Python 3.12 and uv, Make, and Docker Compose on a local Unix
socket. The dedicated Compose stack expects `postgres:16-alpine` to be available locally; it does not pull the image.
Provide your own authorized data snapshot and UI assets. Private sample CSVs are not an app seed.

1. Install dependencies from the repository root:

   ```bash
   uv sync --locked
   npm --prefix web ci
   ```

2. Set `C9_DATA_DIR` to the absolute path of a directory for your no-GRID snapshot:

   ```bash
   export C9_DATA_DIR=/absolute/path/to/data
   ```

   If you do not already have a finished snapshot, build one from sources you are authorized to use:

   ```bash
   make fetch-leaguepedia fetch-gptilt fetch-oracles_elixir fetch-cdragon
   uv run python scripts/build_core.py --without-grid
   uv run python scripts/build_duckdb.py --without-grid
   uv run python scripts/validate.py --all --without-grid
   ```

   The fetch targets contact their upstream sources. Each corresponding fetch script accepts `--offline` to use
   existing local inputs instead. A no-GRID build does not provide GRID event-level reports. `make all` includes
   the licensed GRID fetch and is not the setup path above.

3. Start the dedicated local database and load the no-GRID snapshot. Select a local Unix Docker context, not a
   remote context or a forwarded port. Keep the loader DSN confined to the loader subshell; never print it or
   save it in `.env`. Leave `DOCKER_HOST` and `PGSERVICE` unset for local app provisioning.

   ```bash
   docker compose up -d --wait postgres
   (
     set +x
     unset PGSERVICE
     C9_POSTGRES_DSN="$(docker compose exec -T --user postgres postgres sh -c 'cat "$PGDATA/c9-etl.dsn"')" || exit 1
     export C9_POSTGRES_DSN
     uv run c9-etl --without-grid
   )
   ```

   Wait for `ETL OK` before starting the app. See the [ETL guide](.agents/skills/etl/SKILL.md#start-and-load)
   if your existing local volume predates the storage bootstrap.

4. Provision the restricted local app login and build the UI and API. Build and development commands fetch pinned
   public art by default. To use an authorized local asset directory instead, set `RIFT_ASSET_DIR`; the
   [asset copy script](web/scripts/copy-assets.mjs) lists the required files and layout.

   ```bash
   go run ./cmd/c9-app-provision
   make build
   ./bin/rift-console
   ```

   Open the loopback URL printed by the server. For development, run `make dev-api` first, then run `make dev-ui`
   in another terminal with `API_PORT` set to the printed API port. Open the Vite loopback URL.
   See [Tests and CI](.agents/skills/tests-and-ci/SKILL.md) before running `make test`.

## Hosted access

For a hosted instance, use the URL and access instructions supplied by its operator. The commands above are for
local development, not hosted deployment.

## Query the local dataset

Open the catalog from the shell where you set `C9_DATA_DIR`:

```python
import duckdb, os
con = duckdb.connect(os.environ["C9_DATA_DIR"] + "/c9.duckdb", read_only=True)
con.execute("select * from v_row_counts order by 1").fetchall()
```

Column-level documentation is in [.agents/skills/dataset/references/data_dictionary.md](.agents/skills/dataset/references/data_dictionary.md); per-source notes (fetch rules,
extraction rules, invariants) are in [.agents/skills/dataset/references/sources/](.agents/skills/dataset/references/sources/).

## Sources

| Source | URL | Used for |
|---|---|---|
| GRID (starter repository, proprietary) | https://github.com/cloud9esports/stl-hackathon-2026-grid-starter | LCK series event feeds and the meta tables: box scores, drafts, kills, objectives, structures |
| Leaguepedia (Cargo API) | https://lol.fandom.com/api.php | Tournaments, matches, scoreboard games, player rows, picks and bans |
| gptilt (HuggingFace dataset) | https://huggingface.co/datasets/gptilt/lol-esports-matches | A pinned copy of Leaguepedia tournaments, matches and games |
| Oracle's Elixir | https://oracleselixir.com/tools/downloads | Per-game team and player stat lines with timed states; the team keys |
| CommunityDragon | https://raw.communitydragon.org/ | Champion, item, rune and summoner-spell ids and names per patch; splash art and role icons in the web build |
| Riot Games Data Dragon | https://ddragon.leagueoflegends.com/ | Champion catalog, champion icons and the Summoner's Rift map image in the web build (pinned public art) |
| lolesports | https://static.lolesports.com/ | League and team logo files in the web build (pinned public art) |

## What was pulled

Scope: League of Legends, 2025 and 2026, the LCK, plus the games of LCK teams at First Stand, the
Mid-Season Invitational and Worlds (Worlds Play-In counts as Worlds). Excluded: LCK Challengers League, LCK
Academy, the Esports World Cup, the KeSPA Cup and the MSI showmatch. An "LCK team" is a team name (casefolded,
alphanumeric only) seen in that year's LCK tournaments; an international match or game is kept when at least one
side is an LCK team.

| Source | What was pulled | Where it lands |
|---|---|---|
| GRID | A sparse, blobless, depth-1 clone of the starter repository: markdown docs, `lol/series.csv`, `meta/*.csv` and only the feed files of series whose event starts with `LCK - `. Feeds are streamed with `zstandard` and never decompressed to disk. | clone at `$STL_DATA_DIR`; tables in `processed/grid/` |
| Leaguepedia | Five Cargo tables (tournaments, match schedule, scoreboard games, scoreboard players, picks and bans) with the scope filter and a per-table field allow-list in `src/c9data/sources/leaguepedia/fields.py`. | `cache/leaguepedia/`, `processed/leaguepedia/` |
| gptilt | The three Parquet files (tournaments, matches, games) at one pinned revision, filtered to the same scope. | `raw/gptilt/`, `processed/gptilt/` |
| Oracle's Elixir | The 2025 and 2026 yearly CSVs, deduplicated, filtered to the scope; 12 rows per game (10 players, 2 teams). | `raw/oracles_elixir/`, `processed/oracles_elixir/` |
| CommunityDragon | For each patch of a committed list (and `latest`): champion summary, items, perks, perk styles, summoner spells, content metadata. Never a directory listing. `--patches` adds more patches. | `raw/cdragon/`, `processed/cdragon/` |
| Core (derived) | Crosswalks built from the tables above: games, teams, champions, patches, aliases, and a player crosswalk. | `processed/core/`, `c9.duckdb` |

## License and terms

The original project source code is licensed under the [MIT License](LICENSE), © 2026 Dongwook Kim. The MIT grant
is for source code only. It does not cover third-party artwork, logos, fonts, dependencies, game assets, or raw,
sample, or derived data. Check each upstream license or permission before use or redistribution. For privately
generated Leaguepedia and gptilt samples, see [Sample attribution](#sample-attribution).

- **GRID: proprietary.** The data is licensed only for building a hackathon project during the hackathon (see
  `LICENSE.md` in the starter clone). The data and everything derived from it (tables, DuckDB views, ids,
  excerpts) stays within your team: never commit, publish or share it. The licence's §4(b) allows two things: showing
  project outputs (results, statistics, charts) to the judges and organizers and at hackathon demos, and including in
  the submission only the small excerpts reasonably necessary to demonstrate the project. It also bans commercial use
  (§3(b)), any use after the hackathon (§3(c)), and training or evaluating a model that is made available outside the
  project or used after the hackathon (§3(d)). Do not publish GRID data or GRID-derived aggregates. For a licensed
  local working copy, the end-of-hackathon purge command is
  `make clean-grid` (see the Purge section of `.agents/skills/etl/SKILL.md`): it purges GRID from the local PostgreSQL
  target, deletes `processed/grid`, the manifest and the old DuckDB file, then rebuilds core and the DuckDB file without
  GRID and reloads PostgreSQL. It does not remove the GRID clone at `$STL_DATA_DIR` or other copies. The licence also
  forbids combining the data to identify, profile or contact any individual (§3(e)); the tables hold in-game handles and
  source ids only.
- **Leaguepedia and gptilt: CC BY-SA 3.0.** Leaguepedia text is licensed CC BY-SA 3.0 and gptilt republishes it.
  Reuse needs attribution and share-alike: anything you redistribute that contains it carries the same licence.
  Leaguepedia etiquette: one process at a time
  (lock file), at least 3 seconds between requests, every response cached on disk, `ratelimited` answers backed off
  and retried, a descriptive User-Agent (`c9-stl-hackathon-dataset/0.1 (local research pipeline)`, plus the optional
  `C9_HTTP_CONTACT` from `.env`, which is never committed). Player pages are never requested.
- **Oracle's Elixir: terms unclear.** The site gives no explicit licence for the downloads. Contact the author, Tim
  Sevenhuysen, before any redistribution. Its files and tables stay in the git-ignored data root.
- **Riot Games art and data.** Data Dragon (champion catalog, champion icons, map image) and lolesports (league and
  team logo files) are Riot Games services. Riot owns the game content they carry; team logos belong to their teams.
  The web build fetches this art as pinned public files by default. None of it is committed.
- **CommunityDragon: unofficial fan project.** CommunityDragon mirrors Riot game files. It supplies the ids and names
  for the data pipeline and the splash art and role icons for the web build. It is fetched and never committed.
- **Not endorsed by Riot Games.** Rift Console isn't endorsed by Riot Games and doesn't reflect the views or opinions of
  Riot Games or anyone officially involved in producing or managing League of Legends. League of Legends and Riot
  Games are trademarks or registered trademarks of Riot Games, Inc.

## Row counts

Query `v_row_counts` in your local DuckDB catalog for the counts of your build. Production counts and GRID
baselines belong outside the tracked tree; do not regenerate this section from them.

<!-- counts:start -->
<!-- counts:end -->

## How sources join

Leaguepedia is the spine: `core_games` has one row per Leaguepedia game and carries the id each other source uses
where a match exists.

### Game and match ids

| Join | Rule |
|---|---|
| Leaguepedia to gptilt | `lp_games.game_id` = `gptilt_games.game_id`; `lp_matches.match_id` = `gptilt_matches.match_id`; `gptilt_games.tournament` = `lp_tournaments.overview_page` = `gptilt_tournaments.tournament_id` |
| Leaguepedia to Oracle's Elixir | `lp_games.riot_platform_game_id` = `gptilt_games.riot_game_id` = `oe_games.game_id` |
| Leaguepedia to GRID | No shared id. The nearest Leaguepedia `datetime_utc` to the GRID `started_at`, within -90 s to +30 s, one-to-one, then verified by the pick sets and the winner (`core_games.grid_picks_agree`, `grid_winner_agree`, `grid_time_delta_s`). GRID `game_number` is not a safe key. |

`core_games` holds all of these ids (`gptilt_game_id`, `oe_game_id`, `riot_platform_game_id`, `grid_game_id`), so a
join through `game_id` is one hop. GRID game ids are UUIDs and series ids are 7-digit numbers; they exist only in
the git-ignored data root.

### Team and player names

- `team_key` is the Oracle's Elixir team id. Other sources map to it through their games (`core_team_aliases`
  lists every name or source id seen and the one key it maps to). There is no hand-kept alias list; join on keys, not
  on names, because names differ across sources, languages and years (GRID `series` and `games` tables even
  disagree on a team's name; use ids).
- Players are in-game handles only. `core_game_participants` links, for each (game, side, champion), the GRID
  player id, the Oracle's Elixir player id and the Leaguepedia handle. It is a separate table: `build_core.py
  --no-player-crosswalk` drops it and nothing else depends on it.
- No real names, birth dates, nationalities, social handles or player-page links are requested or stored.

### Champion ids

`champion_id` is the CommunityDragon `id` with `0 < id < 10000` (standard champions; mode variants have larger ids).
Sources carry names, joined to CommunityDragon on the exact `name` with a casefolded name/alias fallback
(`core_champion_aliases` lists the mapping). A missed ban (`None`) is NULL. GRID character UUIDs map through their
names. Item and rune names change by patch and item names are not unique across ids: `cdragon_items.is_name_canonical`
marks the lowest id for a name within a patch, so name-to-id resolution is deterministic.

### Patch

Canonical form is `"<major>.<minor>"` without zero padding, plus integer `patch_major` and `patch_minor`:

| Source form | Example | Canonical |
|---|---|---|
| GRID, and any `AA.BB` with `AA < 20` | `15.1` | `15.1` |
| Oracle's Elixir (zero-padded) | `15.01` | `15.1` |
| Leaguepedia / gptilt, season-split form `YY.S1.n` | `25.S1.1` | `15.1` |
| Leaguepedia / gptilt, `AA.BB` with `AA >= 20` | `25.05`, `26.20` | `15.5`, `16.20` |

An empty patch is NULL and an unknown shape is an error. Leaguepedia's `LegacyPatch` equals this rule's output on every
game. Every game patch resolves to a CommunityDragon snapshot (`core_patches`); a missing one fails the build with a
`--patches` hint.

## Raw and processed layout

Generated datasets live under `C9_DATA_DIR` and stay out of Git. A licensed GRID clone, if present, lives under
`STL_DATA_DIR` outside every Git tree.

```text
$C9_DATA_DIR/
  raw/{gptilt,oracles_elixir,cdragon}/   downloads as served, plus checksum markers
  cache/leaguepedia/                     one cached API response per query, lock file
  processed/<source>/*.parquet           normalized tables, plus _source.json (revisions, counts)
  processed/core/*.parquet               crosswalks
  processed/manifest.json                validation counts and revisions (validate.py --all --write-manifest)
  c9.duckdb                              views only, absolute Parquet paths, plus v_row_counts, v_grid_games_clean
$STL_DATA_DIR/                           GRID clone (sparse, blobless)
.agents/skills/dataset/references/       data dictionary and per-source notes
```

Tables keep the source's own columns (renamed to snake case) plus canonical patch and key columns; the full column
list is in the data dictionary. Validation (`scripts/validate.py`) checks dataset invariants.

## GRID coverage gaps

- **No international events.** The GRID LoL feeds cover only LCK series of 2025 (LCK Cup, Split 2, Split 3). First
  Stand, MSI and Worlds games come from Leaguepedia, gptilt and Oracle's Elixir only.
- **No 2026 LCK.** GRID stops in 2025; 2026 games have no GRID row (`grid_game_id` is NULL in `core_games`).
- **Invalid series are flagged, not dropped.** Some series end `valid: false` in the feed; their games stay in the
  tables with `series_valid = false`. Other bad games are found by rule, never by an id list: unfinished games,
  games without exactly 10 players that have a character, and games whose picks disagree with Leaguepedia.
  `v_grid_games_clean` keeps only games that pass every rule.
- No LCK Challengers League or Academy series are pulled; `roles` are empty in the feeds; draft timestamps are
  minute-granular; `externalLinks` (including `RIOT_PUUID`) are never extracted.

## VALORANT is out of scope

The GRID starter repository also holds VALORANT matches. This project does not fetch, parse or document them; no
table here concerns VALORANT.

## Privacy and repository rules

- Allow-lists, not block-lists: only the listed Leaguepedia fields are requested. Never requested: `Link`,
  `StatsPage`, team player lists, casters, MVP, interviews, `Player1`/`Player2`, the Players,
  MatchScheduleGame and TournamentRosters tables.
- Column names matching personal-data patterns (PUUID, external links, real or native name, birth, nationality,
  residency, country, social, MVP, casters, interview, stats page, or a `link` word) are rejected when a table is
  written. Handle columns are checked against the `Handle (Real Name)` shape.
- Keep all eight Leaguepedia and gptilt sample CSVs out of Git, on local as well as public branches. The same rule
  applies to GRID data and derivatives, including baseline counts, crosswalk summaries, and source pins.
- Use synthetic data for tests and examples, not private samples or copies of scraped rows. See the
  [core test fixtures](tests/core/core_synthetic.py) and [gptilt test fixtures](tests/gptilt/gptilt_synthetic.py)
  for examples.
- The Git guard (`scripts/validate.py --git-only`) checks the current index, not its history. Its legacy sample
  allow-list does not override the no-samples rule.

<!-- guard:start -->
<!-- guard:end -->

## Sample attribution

If you generate samples for your own inspection, keep them in a private directory outside the Git worktree.
Credit [Leaguepedia and its contributors](https://lol.fandom.com/) for Cargo data and identify
[gptilt/lol-esports-matches](https://huggingface.co/datasets/gptilt/lol-esports-matches) when using its copy.
Both sources use [CC BY-SA 3.0](https://creativecommons.org/licenses/by-sa/3.0/). Record the retrieval date,
the source revision where available, and the changes you make. If you redistribute an adaptation separately,
include that attribution and license it under CC BY-SA 3.0 or a compatible license, not MIT.

The project's sample format selects the competitions and fields in scope, normalizes column names to snake case,
decodes HTML entities, types values, and adds canonical patch labels. Leaguepedia scoreboard and pick/ban inputs
are reshaped to player-game and draft-action rows. The exporter sorts by primary key, applies the sample limit, and represents NULL as an empty cell. These samples use only Leaguepedia and gptilt, not GRID,
Oracle's Elixir, CommunityDragon, or core crosswalks.
