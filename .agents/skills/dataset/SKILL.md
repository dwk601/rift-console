---
name: dataset
description: The local LoL dataset pipeline (src/c9data, scripts/, Makefile) and its outputs in $C9_DATA_DIR (Parquet, c9.duckdb). Use when fetching, normalizing, validating, adding a column or table, querying c9.duckdb, resolving patches, champion or team ids, or touching GRID, Leaguepedia, gptilt, Oracle's Elixir or CommunityDragon. Not for loading into Postgres (etl) or draft/macro feature logic (draft / macro-scouting).
---

# Dataset

The pipeline runs fetch, then core, then db, then validate (`make all`; `.NOTPARALLEL`, so keep it ordered). Paths
resolve in Python (environment first, then `.env`), never in make. In a worktree, set `C9_DATA_DIR` and
`STL_DATA_DIR` as absolute paths. The public checkout has no local dataset, database, or GRID clone.
Use synthetic fixtures for examples and verification.

## Rules

- A table is a `TableSpec` in `src/c9data/**/tables.py`, written with `write_table`, which rejects unknown or
  personal columns, null or duplicate primary keys, and bad types. After any spec change, run `make docs`.
  `references/data_dictionary.md` is generated from the specs.
- Every fetch script has `--offline`. Use it for rebuilds and tests so you do not hit the sources again.
- Bad GRID games are flagged by rule (`finished`, `series_valid`, `n_players_with_character`, pick and winner
  agreement), never by an id list.
- A build without GRID (`--without-grid`) omits GRID tables, core columns with a `grid` word in their names,
  and GRID rows in the alias tables. Downstream code must not require them.
- Patches use the canonical form `"<major>.<minor>"`. `25.S1.1`, `25.05` and `15.01` all map to `15.x`. An unknown
  shape is an error, never a guess.

## Interfaces

- `c9.duckdb` holds views over absolute Parquet paths, so open it read-only. Rebuild the catalog from the
  destination root when copying a dataset, including synthetic fixtures; copying `c9.duckdb` alone keeps the
  original Parquet paths. `v_row_counts` lists counts for the Parquet-backed views. `v_grid_games_clean`
  exists only in builds with GRID.
- `core_games` is the spine: one row per Leaguepedia game, carrying every other source's game id.
- The column reference is `references/data_dictionary.md`. `make docs` reads only TableSpecs. Per-source
  fetch rules and normalization contracts are in `references/sources/<source>.md`.
- Validation checks schema, scope, referential integrity, and consistency with current local inputs. Local counts
  are available from `v_row_counts`, or in `processed/manifest.json` when validation is run with
  `--write-manifest`. Keep the manifest, coverage figures, and crosswalk summaries out of Git.
- `make samples` is an optional export of an existing local Leaguepedia and gptilt build. It writes ignored CSVs
  and an attribution notice under `$C9_DATA_DIR/exports/samples/`, never into the tracked notice directory.
  Source credit and transformations are documented in `data/samples/ATTRIBUTION.md`.

## Unsafe operations

- `make clean-grid` purges the processed dataset and its PostgreSQL load. Use the `etl` skill for target
  setup and purge scope; use `verify` for the scratch run. Do not run it as a repair or test cleanup.
- `fetch_leaguepedia.py --refresh` clears the cache and makes throttled requests again. `fetch_oracles_elixir.py
  --refresh` downloads both CSVs again.

## Verify

Use focused synthetic tests for dataset changes. See `tests-and-ci` for the full suite's local service
requirement. `make validate` needs the data root; run `make docs` after a spec change.
