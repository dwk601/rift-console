# Data dictionary

Generated from the table specs (`src/c9data/**/tables.py`) by `scripts/render_docs.py`; do not edit by hand.
This reference describes schemas only; the public checkout includes no local dataset. After a local build, tables are Parquet files under `$C9_DATA_DIR/processed/<source>/` and views of the same name in `$C9_DATA_DIR/c9.duckdb`. Inspect live counts in `v_row_counts`.

Conventions: `NULL` marks a missing value (for example a missed ban); timestamps are UTC; ids are strings, except CommunityDragon ids (`cdragon_*.id`, `champion_id` columns, integers) and Oracle's Elixir `participant_id`. Canonical patch labels use `<major>.<minor>` without zero padding.

Column kinds:

| Kind | Meaning |
|---|---|
| `champion` | champion name as written by the source |
| `flag` | boolean flag |
| `id` | identifier (source key, join key) |
| `number` | count, measure or ordinal |
| `patch` | patch label |
| `person_handle` | in-game handle (never a real name) |
| `team_name` | team name as written by the source |
| `text` | free text or category |
| `time` | date or timestamp (UTC) |

## GRID (proprietary)

### `grid_series`

One row per LCK GRID series; series_valid is GRID's valid flag at the end of the last feed session that holds games.

Primary key: `series_id`. Columns: 12.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `series_id` | string | id | no |
| `event` | string | text | yes |
| `stage` | string | text | yes |
| `scheduled_start` | timestamp | time | yes |
| `teams_label` | string | text | yes |
| `format` | string | text | yes |
| `series_started_at` | timestamp | time | yes |
| `series_finished` | bool | flag | yes |
| `series_valid` | bool | flag | yes |
| `n_sessions` | int | number | yes |
| `n_games` | int | number | yes |
| `series_winner_team_id` | string | id | yes |

### `grid_games`

One row per game in the final series state; flags mark games that are not clean.

Primary key: `game_id`. Columns: 17.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `series_id` | string | id | no |
| `session` | int | number | yes |
| `game_number` | int | number | yes |
| `map_name` | string | text | yes |
| `patch_raw` | string | patch | yes |
| `patch` | string | patch | yes |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `started_at` | timestamp | time | yes |
| `duration_seconds` | float | number | yes |
| `finished` | bool | flag | yes |
| `winner_team_id` | string | id | yes |
| `blue_team_id` | string | id | yes |
| `red_team_id` | string | id | yes |
| `series_valid` | bool | flag | yes |
| `n_players_with_character` | int | number | yes |

### `grid_game_teams`

Team box score from the last full state of the feed session.

Primary key: `game_id`, `team_id`. Columns: 18.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `team_id` | string | id | no |
| `series_id` | string | id | no |
| `side` | string | text | yes |
| `team_name` | string | team_name | yes |
| `won` | bool | flag | yes |
| `series_score` | int | number | yes |
| `kills` | int | number | yes |
| `deaths` | int | number | yes |
| `assists` | int | number | yes |
| `structures_destroyed` | int | number | yes |
| `net_worth` | float | number | yes |
| `total_money_earned` | float | number | yes |
| `damage_dealt` | float | number | yes |
| `damage_taken` | float | number | yes |
| `vision_score` | float | number | yes |
| `experience_points` | float | number | yes |
| `first_kill` | bool | flag | yes |

### `grid_game_players`

Players that have a character; in-game handles only (names stripped).

Primary key: `game_id`, `player_id`. Columns: 23.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `player_id` | string | id | no |
| `series_id` | string | id | no |
| `team_id` | string | id | yes |
| `side` | string | text | yes |
| `player_name` | string | person_handle | yes |
| `character_id` | string | id | yes |
| `character_name` | string | champion | yes |
| `participation_status` | string | text | yes |
| `kills` | int | number | yes |
| `deaths` | int | number | yes |
| `assists` | int | number | yes |
| `structures_destroyed` | int | number | yes |
| `net_worth` | float | number | yes |
| `total_money_earned` | float | number | yes |
| `damage_dealt` | float | number | yes |
| `damage_taken` | float | number | yes |
| `vision_score` | float | number | yes |
| `experience_points` | float | number | yes |
| `first_kill` | bool | flag | yes |
| `finished` | bool | flag | yes |
| `series_valid` | bool | flag | yes |
| `n_players_with_character` | int | number | yes |

### `grid_draft_actions`

Draft actions by LIFO replay with undo; equals the final state's draftActions (timestamps are minute-granular).

Primary key: `game_id`, `sequence_number`. Columns: 10.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `sequence_number` | int | number | no |
| `series_id` | string | id | no |
| `action_type` | string | text | yes |
| `team_id` | string | id | yes |
| `side` | string | text | yes |
| `character_id` | string | id | yes |
| `character_name` | string | champion | yes |
| `occurred_at` | timestamp | time | yes |
| `event_id` | string | id | yes |

### `grid_kill_events`

player-/team-/game-killed-player events; assist_player_ids is comma-joined.

Primary key: `event_id`. Columns: 17.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `event_id` | string | id | no |
| `game_id` | string | id | no |
| `series_id` | string | id | no |
| `sequence_number` | int | number | yes |
| `occurred_at` | timestamp | time | yes |
| `clock_seconds` | float | number | yes |
| `killer_type` | string | text | yes |
| `killer_player_id` | string | id | yes |
| `killer_team_id` | string | id | yes |
| `victim_player_id` | string | id | yes |
| `victim_team_id` | string | id | yes |
| `killer_x` | float | number | yes |
| `killer_y` | float | number | yes |
| `victim_x` | float | number | yes |
| `victim_y` | float | number | yes |
| `assist_player_ids` | string | text | yes |
| `n_assists` | int | number | yes |

### `grid_objective_events`

category 'slay' (typed slays, generic slayDragon dropped) or 'plate' (union of player- and team-completed turret plate events).

Primary key: `event_id`. Columns: 13.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `event_id` | string | id | no |
| `game_id` | string | id | no |
| `series_id` | string | id | no |
| `sequence_number` | int | number | yes |
| `occurred_at` | timestamp | time | yes |
| `clock_seconds` | float | number | yes |
| `category` | string | text | yes |
| `objective_type` | string | text | yes |
| `actor_type` | string | text | yes |
| `player_id` | string | id | yes |
| `team_id` | string | id | yes |
| `x` | float | number | yes |
| `y` | float | number | yes |

### `grid_structure_events`

{player,team}-destroyed-{tower,fortifier,base}; the duplicate *-completed-destroy* events are dropped.

Primary key: `event_id`. Columns: 14.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `event_id` | string | id | no |
| `game_id` | string | id | no |
| `series_id` | string | id | no |
| `sequence_number` | int | number | yes |
| `occurred_at` | timestamp | time | yes |
| `clock_seconds` | float | number | yes |
| `structure_type` | string | text | yes |
| `structure_id` | string | id | yes |
| `structure_side` | string | text | yes |
| `actor_type` | string | text | yes |
| `player_id` | string | id | yes |
| `team_id` | string | id | yes |
| `x` | float | number | yes |
| `y` | float | number | yes |

## Leaguepedia

### `lp_tournaments`

Leaguepedia tournaments in scope (LCK and international events, 2025-2026).

Primary key: `overview_page`. Columns: 12.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `overview_page` | string | id | yes |
| `name` | string | text | yes |
| `league` | string | text | yes |
| `region` | string | text | yes |
| `year` | int | number | yes |
| `date_start` | date | time | yes |
| `date` | date | time | yes |
| `tournament_level` | string | text | yes |
| `is_official` | bool | flag | yes |
| `is_qualifier` | bool | flag | yes |
| `split` | string | text | yes |
| `event_type` | string | text | yes |

### `lp_matches`

Leaguepedia matches with at least one LCK team of that year.

Primary key: `match_id`. Columns: 23.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `match_id` | string | id | yes |
| `overview_page` | string | id | yes |
| `team1` | string | team_name | yes |
| `team2` | string | team_name | yes |
| `winner` | int | number | yes |
| `team1_score` | int | number | yes |
| `team2_score` | int | number | yes |
| `best_of` | int | number | yes |
| `datetime_utc` | timestamp | time | yes |
| `tab` | string | text | yes |
| `round` | string | text | yes |
| `phase` | string | text | yes |
| `patch` | string | patch | yes |
| `patch_canonical` | string | patch | yes |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `match_day` | int | number | yes |
| `n_match_in_tab` | int | number | yes |
| `n_tab_in_page` | int | number | yes |
| `is_tiebreaker` | bool | flag | yes |
| `is_nullified` | bool | flag | yes |
| `ff` | string | text | yes |
| `shown_name` | string | text | yes |

### `lp_games`

Leaguepedia scoreboard games with at least one LCK team of that year.

Primary key: `game_id`. Columns: 46.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | yes |
| `match_id` | string | id | yes |
| `overview_page` | string | id | yes |
| `tournament` | string | text | yes |
| `team1` | string | team_name | yes |
| `team2` | string | team_name | yes |
| `win_team` | string | team_name | yes |
| `loss_team` | string | team_name | yes |
| `datetime_utc` | timestamp | time | yes |
| `team1_score` | int | number | yes |
| `team2_score` | int | number | yes |
| `winner` | int | number | yes |
| `gamelength` | string | text | yes |
| `gamelength_number` | float | number | yes |
| `team1_bans` | string | champion | yes |
| `team2_bans` | string | champion | yes |
| `team1_picks` | string | champion | yes |
| `team2_picks` | string | champion | yes |
| `team1_dragons` | int | number | yes |
| `team1_barons` | int | number | yes |
| `team1_towers` | int | number | yes |
| `team1_gold` | int | number | yes |
| `team1_kills` | int | number | yes |
| `team1_rift_heralds` | int | number | yes |
| `team1_void_grubs` | int | number | yes |
| `team1_atakhans` | int | number | yes |
| `team1_inhibitors` | int | number | yes |
| `team2_dragons` | int | number | yes |
| `team2_barons` | int | number | yes |
| `team2_towers` | int | number | yes |
| `team2_gold` | int | number | yes |
| `team2_kills` | int | number | yes |
| `team2_rift_heralds` | int | number | yes |
| `team2_void_grubs` | int | number | yes |
| `team2_atakhans` | int | number | yes |
| `team2_inhibitors` | int | number | yes |
| `patch` | string | patch | yes |
| `legacy_patch` | string | patch | yes |
| `patch_canonical` | string | patch | yes |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `n_game_in_match` | int | number | yes |
| `gamename` | string | text | yes |
| `riot_platform_game_id` | string | id | yes |
| `riot_version` | string | text | yes |
| `vod` | string | text | yes |

### `lp_game_players`

One row per player per game (in-game handles only), games in lp_games.

Primary key: `unique_line`. Columns: 30.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `unique_line` | string | id | yes |
| `game_id` | string | id | yes |
| `match_id` | string | id | yes |
| `overview_page` | string | id | yes |
| `name` | string | person_handle | yes |
| `champion` | string | champion | yes |
| `kills` | int | number | yes |
| `deaths` | int | number | yes |
| `assists` | int | number | yes |
| `summoner_spells` | string | text | yes |
| `gold` | int | number | yes |
| `cs` | int | number | yes |
| `damage_to_champions` | int | number | yes |
| `vision_score` | int | number | yes |
| `items` | string | text | yes |
| `trinket` | string | text | yes |
| `keystone_rune` | string | text | yes |
| `primary_tree` | string | text | yes |
| `secondary_tree` | string | text | yes |
| `runes` | string | text | yes |
| `team_kills` | int | number | yes |
| `team_gold` | int | number | yes |
| `team` | string | team_name | yes |
| `team_vs` | string | team_name | yes |
| `player_win` | bool | flag | yes |
| `datetime_utc` | timestamp | time | yes |
| `side` | int | number | yes |
| `role` | string | text | yes |
| `role_number` | int | number | yes |
| `ingame_role` | string | text | yes |

### `lp_draft_actions`

Ban and pick slots (10 bans, 10 picks per game; missed bans are NULL), games in lp_games. side is the lp_games side (1 = team1 = blue).

Primary key: `game_id`, `side`, `action`, `slot`. Columns: 12.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | yes |
| `side` | int | number | yes |
| `action` | string | text | yes |
| `slot` | int | number | yes |
| `pb_team_number` | int | number | yes |
| `match_id` | string | id | yes |
| `overview_page` | string | id | yes |
| `team` | string | team_name | yes |
| `champion` | string | champion | yes |
| `role` | string | text | yes |
| `is_complete` | bool | flag | yes |
| `pb_unique_line` | string | id | yes |

## gptilt

### `gptilt_tournaments`

Scoped tournaments (LCK and international events, 2025-2026); tournament_id is the Leaguepedia OverviewPage.

Primary key: `tournament_id`. Columns: 10.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `tournament_id` | string | id | no |
| `name` | string | text | no |
| `league` | string | text | no |
| `region` | string | text | no |
| `split` | string | text | yes |
| `year` | int | number | no |
| `tier` | string | text | yes |
| `date_start` | date | time | yes |
| `date_end` | date | time | yes |
| `source_url` | string | text | yes |

### `gptilt_matches`

Matches of scoped tournaments with at least one LCK team (LCK teams are those seen in that year's LCK tournaments).

Primary key: `match_id`. Columns: 11.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `match_id` | string | id | no |
| `tournament` | string | id | no |
| `tab` | string | text | yes |
| `team1` | string | team_name | no |
| `team2` | string | team_name | no |
| `team1_score` | int | number | yes |
| `team2_score` | int | number | yes |
| `winner` | int | number | yes |
| `best_of` | int | number | yes |
| `datetime_utc` | timestamp | time | yes |
| `source_url` | string | text | yes |

### `gptilt_games`

Games of the scoped matches; game_id is the Leaguepedia GameId, riot_game_id the RiotPlatformGameId. Picks and bans are in draft-list order; a missed ban is NULL.

Primary key: `game_id`. Columns: 33.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `match_id` | string | id | no |
| `tournament` | string | id | no |
| `game_number` | int | number | yes |
| `datetime_utc` | timestamp | time | yes |
| `patch` | string | patch | yes |
| `team_blue` | string | team_name | no |
| `team_red` | string | team_name | no |
| `winner` | string | team_name | yes |
| `picks_blue_1` | string | champion | yes |
| `picks_blue_2` | string | champion | yes |
| `picks_blue_3` | string | champion | yes |
| `picks_blue_4` | string | champion | yes |
| `picks_blue_5` | string | champion | yes |
| `picks_red_1` | string | champion | yes |
| `picks_red_2` | string | champion | yes |
| `picks_red_3` | string | champion | yes |
| `picks_red_4` | string | champion | yes |
| `picks_red_5` | string | champion | yes |
| `bans_blue_1` | string | champion | yes |
| `bans_blue_2` | string | champion | yes |
| `bans_blue_3` | string | champion | yes |
| `bans_blue_4` | string | champion | yes |
| `bans_blue_5` | string | champion | yes |
| `bans_red_1` | string | champion | yes |
| `bans_red_2` | string | champion | yes |
| `bans_red_3` | string | champion | yes |
| `bans_red_4` | string | champion | yes |
| `bans_red_5` | string | champion | yes |
| `gamelength_seconds` | int | number | yes |
| `riot_game_id` | string | id | yes |
| `vod` | string | text | yes |
| `source_url` | string | text | yes |

## Oracle's Elixir

### `oe_games`

One row per game (Oracle's Elixir gameid). LCK 2025-2026 plus international games with an LCK team.

Primary key: `game_id`. Columns: 18.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `league` | string | text | no |
| `year` | int | number | no |
| `split` | string | text | yes |
| `playoffs` | bool | flag | no |
| `game_date` | timestamp | time | no |
| `game_number` | int | number | no |
| `patch_raw` | string | patch | yes |
| `patch` | string | patch | yes |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `data_complete` | bool | flag | no |
| `game_length_s` | int | number | no |
| `blue_team_id` | string | id | no |
| `red_team_id` | string | id | no |
| `winner_team_id` | string | id | no |
| `winner_side` | string | text | no |
| `source_file_year` | int | number | no |

### `oe_game_teams`

One row per team per game (the participantid 100/200 rows), with team-level totals.

Primary key: `game_id`, `side`. Columns: 140.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `side` | string | text | no |
| `team_id` | string | id | no |
| `team_name` | string | team_name | no |
| `win` | bool | flag | no |
| `ban1` | string | champion | yes |
| `ban2` | string | champion | yes |
| `ban3` | string | champion | yes |
| `ban4` | string | champion | yes |
| `ban5` | string | champion | yes |
| `pick1` | string | champion | yes |
| `pick2` | string | champion | yes |
| `pick3` | string | champion | yes |
| `pick4` | string | champion | yes |
| `pick5` | string | champion | yes |
| `first_pick` | bool | flag | yes |
| `firstblood` | bool | flag | yes |
| `firstdragon` | bool | flag | yes |
| `firstherald` | bool | flag | yes |
| `firstbaron` | bool | flag | yes |
| `firsttower` | bool | flag | yes |
| `firstmidtower` | bool | flag | yes |
| `firsttothreetowers` | bool | flag | yes |
| `kills` | int | number | yes |
| `deaths` | int | number | yes |
| `assists` | int | number | yes |
| `doublekills` | int | number | yes |
| `triplekills` | int | number | yes |
| `quadrakills` | int | number | yes |
| `pentakills` | int | number | yes |
| `dragons` | int | number | yes |
| `opp_dragons` | int | number | yes |
| `elementaldrakes` | int | number | yes |
| `opp_elementaldrakes` | int | number | yes |
| `infernals` | int | number | yes |
| `mountains` | int | number | yes |
| `clouds` | int | number | yes |
| `oceans` | int | number | yes |
| `chemtechs` | int | number | yes |
| `hextechs` | int | number | yes |
| `dragons_unknown` | int | number | yes |
| `elders` | int | number | yes |
| `opp_elders` | int | number | yes |
| `heralds` | int | number | yes |
| `opp_heralds` | int | number | yes |
| `void_grubs` | int | number | yes |
| `opp_void_grubs` | int | number | yes |
| `barons` | int | number | yes |
| `opp_barons` | int | number | yes |
| `atakhans` | int | number | yes |
| `opp_atakhans` | int | number | yes |
| `towers` | int | number | yes |
| `opp_towers` | int | number | yes |
| `turretplates` | int | number | yes |
| `opp_turretplates` | int | number | yes |
| `inhibitors` | int | number | yes |
| `opp_inhibitors` | int | number | yes |
| `damagetochampions` | int | number | yes |
| `damagetotowers` | int | number | yes |
| `wardsplaced` | int | number | yes |
| `wardskilled` | int | number | yes |
| `controlwardsbought` | int | number | yes |
| `visionscore` | int | number | yes |
| `totalgold` | int | number | yes |
| `earnedgold` | int | number | yes |
| `goldspent` | int | number | yes |
| `minionkills` | int | number | yes |
| `monsterkills` | int | number | yes |
| `team_kpm` | float | number | yes |
| `ckpm` | float | number | yes |
| `dpm` | float | number | yes |
| `damagetakenperminute` | float | number | yes |
| `damagemitigatedperminute` | float | number | yes |
| `wpm` | float | number | yes |
| `wcpm` | float | number | yes |
| `vspm` | float | number | yes |
| `earned_gpm` | float | number | yes |
| `gspd` | float | number | yes |
| `gpr` | float | number | yes |
| `cspm` | float | number | yes |
| `goldat10` | int | number | yes |
| `xpat10` | int | number | yes |
| `csat10` | int | number | yes |
| `opp_goldat10` | int | number | yes |
| `opp_xpat10` | int | number | yes |
| `opp_csat10` | int | number | yes |
| `golddiffat10` | int | number | yes |
| `xpdiffat10` | int | number | yes |
| `csdiffat10` | int | number | yes |
| `killsat10` | int | number | yes |
| `assistsat10` | int | number | yes |
| `deathsat10` | int | number | yes |
| `opp_killsat10` | int | number | yes |
| `opp_assistsat10` | int | number | yes |
| `opp_deathsat10` | int | number | yes |
| `goldat15` | int | number | yes |
| `xpat15` | int | number | yes |
| `csat15` | int | number | yes |
| `opp_goldat15` | int | number | yes |
| `opp_xpat15` | int | number | yes |
| `opp_csat15` | int | number | yes |
| `golddiffat15` | int | number | yes |
| `xpdiffat15` | int | number | yes |
| `csdiffat15` | int | number | yes |
| `killsat15` | int | number | yes |
| `assistsat15` | int | number | yes |
| `deathsat15` | int | number | yes |
| `opp_killsat15` | int | number | yes |
| `opp_assistsat15` | int | number | yes |
| `opp_deathsat15` | int | number | yes |
| `goldat20` | int | number | yes |
| `xpat20` | int | number | yes |
| `csat20` | int | number | yes |
| `opp_goldat20` | int | number | yes |
| `opp_xpat20` | int | number | yes |
| `opp_csat20` | int | number | yes |
| `golddiffat20` | int | number | yes |
| `xpdiffat20` | int | number | yes |
| `csdiffat20` | int | number | yes |
| `killsat20` | int | number | yes |
| `assistsat20` | int | number | yes |
| `deathsat20` | int | number | yes |
| `opp_killsat20` | int | number | yes |
| `opp_assistsat20` | int | number | yes |
| `opp_deathsat20` | int | number | yes |
| `goldat25` | int | number | yes |
| `xpat25` | int | number | yes |
| `csat25` | int | number | yes |
| `opp_goldat25` | int | number | yes |
| `opp_xpat25` | int | number | yes |
| `opp_csat25` | int | number | yes |
| `golddiffat25` | int | number | yes |
| `xpdiffat25` | int | number | yes |
| `csdiffat25` | int | number | yes |
| `killsat25` | int | number | yes |
| `assistsat25` | int | number | yes |
| `deathsat25` | int | number | yes |
| `opp_killsat25` | int | number | yes |
| `opp_assistsat25` | int | number | yes |
| `opp_deathsat25` | int | number | yes |

### `oe_game_players`

One row per player per game (participantid 1-10); in-game handle and Oracle's Elixir ids only.

Primary key: `game_id`, `participant_id`. Columns: 103.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `participant_id` | int | number | no |
| `side` | string | text | no |
| `position` | string | text | no |
| `player_id` | string | id | no |
| `player_handle` | string | person_handle | no |
| `team_id` | string | id | no |
| `team_name` | string | team_name | no |
| `champion` | string | champion | no |
| `win` | bool | flag | no |
| `firstblood` | bool | flag | yes |
| `firstbloodkill` | bool | flag | yes |
| `firstbloodassist` | bool | flag | yes |
| `firstbloodvictim` | bool | flag | yes |
| `kills` | int | number | yes |
| `deaths` | int | number | yes |
| `assists` | int | number | yes |
| `doublekills` | int | number | yes |
| `triplekills` | int | number | yes |
| `quadrakills` | int | number | yes |
| `pentakills` | int | number | yes |
| `damagetochampions` | int | number | yes |
| `damagetotowers` | int | number | yes |
| `wardsplaced` | int | number | yes |
| `wardskilled` | int | number | yes |
| `controlwardsbought` | int | number | yes |
| `visionscore` | int | number | yes |
| `totalgold` | int | number | yes |
| `earnedgold` | int | number | yes |
| `goldspent` | int | number | yes |
| `total_cs` | int | number | yes |
| `minionkills` | int | number | yes |
| `monsterkills` | int | number | yes |
| `dpm` | float | number | yes |
| `damageshare` | float | number | yes |
| `damagetakenperminute` | float | number | yes |
| `damagemitigatedperminute` | float | number | yes |
| `wpm` | float | number | yes |
| `wcpm` | float | number | yes |
| `vspm` | float | number | yes |
| `earned_gpm` | float | number | yes |
| `earnedgoldshare` | float | number | yes |
| `cspm` | float | number | yes |
| `goldat10` | int | number | yes |
| `xpat10` | int | number | yes |
| `csat10` | int | number | yes |
| `opp_goldat10` | int | number | yes |
| `opp_xpat10` | int | number | yes |
| `opp_csat10` | int | number | yes |
| `golddiffat10` | int | number | yes |
| `xpdiffat10` | int | number | yes |
| `csdiffat10` | int | number | yes |
| `killsat10` | int | number | yes |
| `assistsat10` | int | number | yes |
| `deathsat10` | int | number | yes |
| `opp_killsat10` | int | number | yes |
| `opp_assistsat10` | int | number | yes |
| `opp_deathsat10` | int | number | yes |
| `goldat15` | int | number | yes |
| `xpat15` | int | number | yes |
| `csat15` | int | number | yes |
| `opp_goldat15` | int | number | yes |
| `opp_xpat15` | int | number | yes |
| `opp_csat15` | int | number | yes |
| `golddiffat15` | int | number | yes |
| `xpdiffat15` | int | number | yes |
| `csdiffat15` | int | number | yes |
| `killsat15` | int | number | yes |
| `assistsat15` | int | number | yes |
| `deathsat15` | int | number | yes |
| `opp_killsat15` | int | number | yes |
| `opp_assistsat15` | int | number | yes |
| `opp_deathsat15` | int | number | yes |
| `goldat20` | int | number | yes |
| `xpat20` | int | number | yes |
| `csat20` | int | number | yes |
| `opp_goldat20` | int | number | yes |
| `opp_xpat20` | int | number | yes |
| `opp_csat20` | int | number | yes |
| `golddiffat20` | int | number | yes |
| `xpdiffat20` | int | number | yes |
| `csdiffat20` | int | number | yes |
| `killsat20` | int | number | yes |
| `assistsat20` | int | number | yes |
| `deathsat20` | int | number | yes |
| `opp_killsat20` | int | number | yes |
| `opp_assistsat20` | int | number | yes |
| `opp_deathsat20` | int | number | yes |
| `goldat25` | int | number | yes |
| `xpat25` | int | number | yes |
| `csat25` | int | number | yes |
| `opp_goldat25` | int | number | yes |
| `opp_xpat25` | int | number | yes |
| `opp_csat25` | int | number | yes |
| `golddiffat25` | int | number | yes |
| `xpdiffat25` | int | number | yes |
| `csdiffat25` | int | number | yes |
| `killsat25` | int | number | yes |
| `assistsat25` | int | number | yes |
| `deathsat25` | int | number | yes |
| `opp_killsat25` | int | number | yes |
| `opp_assistsat25` | int | number | yes |
| `opp_deathsat25` | int | number | yes |

## CommunityDragon

### `cdragon_champions`

Champion summary per patch. is_standard = 0 < id < 10000 (mode variants and the None placeholder are kept but flagged).

Primary key: `patch`, `id`. Columns: 9.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | no |
| `patch_minor` | int | number | no |
| `source_dir` | string | text | no |
| `id` | int | id | no |
| `name` | string | champion | yes |
| `alias` | string | text | yes |
| `roles` | string | text | yes |
| `is_standard` | bool | flag | no |

### `cdragon_items`

Items per patch. is_sr = id < 10000 (standard id space). is_name_canonical marks the lowest id carrying a non-empty name in that patch.

Primary key: `patch`, `id`. Columns: 17.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | no |
| `patch_minor` | int | number | no |
| `source_dir` | string | text | no |
| `id` | int | id | no |
| `name` | string | text | yes |
| `price` | int | number | yes |
| `price_total` | int | number | yes |
| `in_store` | bool | flag | yes |
| `active` | bool | flag | yes |
| `is_enchantment` | bool | flag | yes |
| `required_champion` | string | text | yes |
| `categories` | string | text | yes |
| `from_ids` | string | text | yes |
| `to_ids` | string | text | yes |
| `is_sr` | bool | flag | no |
| `is_name_canonical` | bool | flag | no |

### `cdragon_perks`

Runes (perks) per patch.

Primary key: `patch`, `id`. Columns: 10.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | no |
| `patch_minor` | int | number | no |
| `source_dir` | string | text | no |
| `id` | int | id | no |
| `name` | string | text | yes |
| `major_change_patch_version` | string | text | yes |
| `short_desc` | string | text | yes |
| `long_desc` | string | text | yes |
| `recommendation_descriptor` | string | text | yes |

### `cdragon_perkstyles`

Rune trees (styles) per patch; slots_json holds the slot layout as compact JSON.

Primary key: `patch`, `id`. Columns: 13.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | no |
| `patch_minor` | int | number | no |
| `source_dir` | string | text | no |
| `id` | int | id | no |
| `name` | string | text | yes |
| `tooltip` | string | text | yes |
| `is_advanced` | bool | flag | yes |
| `allowed_sub_styles` | string | text | yes |
| `default_page_name` | string | text | yes |
| `default_sub_style` | int | id | yes |
| `default_perks` | string | text | yes |
| `slots_json` | string | text | yes |

### `cdragon_summoner_spells`

Summoner spells per patch.

Primary key: `patch`, `id`. Columns: 10.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | no |
| `patch_minor` | int | number | no |
| `source_dir` | string | text | no |
| `id` | int | id | no |
| `name` | string | text | yes |
| `description` | string | text | yes |
| `summoner_level` | int | number | yes |
| `cooldown` | float | number | yes |
| `game_modes` | string | text | yes |

## Core crosswalks (derived)

### `core_games`

One row per Leaguepedia game in scope, with the ids it carries in gptilt, Oracle's Elixir and GRID.

Primary key: `game_id`. Columns: 27.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `match_id` | string | id | yes |
| `overview_page` | string | id | yes |
| `tournament` | string | text | yes |
| `league` | string | text | yes |
| `year` | int | number | yes |
| `is_lck` | bool | flag | yes |
| `datetime_utc` | timestamp | time | yes |
| `patch` | string | patch | yes |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `n_game_in_match` | int | number | yes |
| `riot_platform_game_id` | string | id | yes |
| `gptilt_game_id` | string | id | yes |
| `oe_game_id` | string | id | yes |
| `blue_team_key` | string | id | yes |
| `red_team_key` | string | id | yes |
| `winner_team_key` | string | id | yes |
| `winner_side` | string | text | yes |
| `blue_team_name` | string | team_name | yes |
| `red_team_name` | string | team_name | yes |
| `grid_game_id` | string | id | yes |
| `grid_series_id` | string | id | yes |
| `grid_series_valid` | bool | flag | yes |
| `grid_picks_agree` | bool | flag | yes |
| `grid_winner_agree` | bool | flag | yes |
| `grid_time_delta_s` | float | number | yes |

### `core_teams`

One row per team (key = Oracle's Elixir team id); name is the latest one seen.

Primary key: `team_key`. Columns: 6.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `team_key` | string | id | no |
| `team_name` | string | team_name | yes |
| `is_lck` | bool | flag | yes |
| `n_games` | int | number | yes |
| `first_game_utc` | timestamp | time | yes |
| `last_game_utc` | timestamp | time | yes |

### `core_team_aliases`

Every team name (kind name) or source team id (kind id) seen in a source, mapped to one team key.

Primary key: `source`, `alias_kind`, `alias`. Columns: 5.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `source` | string | text | no |
| `alias_kind` | string | text | no |
| `alias` | string | team_name | no |
| `team_key` | string | id | no |
| `n_games` | int | number | yes |

### `core_champions`

Standard CommunityDragon champions (0 < id < 10000), name as of the latest patch holding the id.

Primary key: `champion_id`. Columns: 4.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `champion_id` | int | id | no |
| `name` | string | champion | yes |
| `alias` | string | champion | yes |
| `latest_patch` | string | patch | yes |

### `core_champion_aliases`

Every champion name seen in a source, mapped to one champion id (exact name, else casefolded).

Primary key: `source`, `alias`. Columns: 4.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `source` | string | text | no |
| `alias` | string | champion | no |
| `champion_id` | int | id | no |
| `match_kind` | string | text | yes |

### `core_patches`

Canonical patches: those with games and those with a CommunityDragon snapshot.

Primary key: `patch`. Columns: 7.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `patch` | string | patch | no |
| `patch_major` | int | number | yes |
| `patch_minor` | int | number | yes |
| `cdragon_source_dir` | string | text | yes |
| `n_games` | int | number | yes |
| `first_game_utc` | timestamp | time | yes |
| `last_game_utc` | timestamp | time | yes |

### `core_game_participants`

In-game handles and source ids of the same player for one (game, side, champion); no personal fields.

Primary key: `game_id`, `side`, `champion_id`. Columns: 10.

| Column | Type | Kind | Nullable |
|---|---|---|---|
| `game_id` | string | id | no |
| `side` | string | text | no |
| `champion_id` | int | id | no |
| `team_key` | string | id | yes |
| `role` | string | text | yes |
| `lp_unique_line` | string | id | yes |
| `lp_player_handle` | string | person_handle | yes |
| `oe_player_id` | string | id | yes |
| `oe_player_handle` | string | person_handle | yes |
| `grid_player_id` | string | id | yes |

Builds without GRID (`--without-grid`, `make clean-grid`) drop every column whose name has a `grid` word from the core tables.

## DuckDB views

`c9.duckdb` holds views only (absolute Parquet paths), one per table above, plus:

- `v_row_counts`: one row per view: `table_name`, `row_count`.
- `v_grid_games_clean`: GRID games usable for analysis: finished, 10 players with a character, valid series, and picks and winner agreeing with Leaguepedia (joined to `core_games`). Present only in builds with GRID.
