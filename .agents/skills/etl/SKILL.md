---
name: etl
description: Load the c9 dataset into PostgreSQL (local or hosted), change ETL storage or migrations, or purge GRID from the processed dataset and PostgreSQL. For fetching and normalization, use dataset.
---

# ETL: c9 dataset → PostgreSQL

## Local target

Leave `C9_TARGET_PROFILE` unset for the repo's `c9-etl` Compose project. Compose will not pull the
`postgres:16-alpine` image; it must already be available locally. From the repo root:

```sh
docker compose up -d --wait postgres
```

Compose waits for the `postgres` service to be healthy. It binds only `127.0.0.1:55432`; the normal target is
`c9` with the restricted `c9_etl` login. Bootstrap writes the generated loader DSN to a private file in the
container's data volume. With shell tracing disabled, capture it only into the loader's process environment:

```sh
(
  set +x
  unset PGSERVICE
  C9_POSTGRES_DSN="$(docker compose exec -T --user postgres postgres sh -c 'cat "$PGDATA/c9-etl.dsn"')" || exit 1
  export C9_POSTGRES_DSN
  make etl
)
```

Never print the DSN, put it on the command line, save it in `.env`, or copy it into logs or handoffs. The guard
reads `C9_POSTGRES_DSN` from the process environment and checks the explicit loopback endpoint, login, live
privileges and protected bootstrap markers before any reload. The test harness supplies its own disposable DB
and loader login instead. If upgrading an original dedicated local volume that lacks the storage marker, use the
one-time guarded storage bootstrap; do not delete the volume to repair it:

```sh
docker compose exec -T --user postgres postgres psql -Xq --no-password --set=ON_ERROR_STOP=1 \
  --username=postgres --host=/var/run/postgresql --port=55432 --dbname=c9 < bootstrap/etl-storage.sql
```

## Private profiles: hosted and disposable

Run from the operator checkout as root in the Linux Docker host namespace. Set `V` to the absolute path to
Python in the packaged venv configured for this checkout. Choose `PROFILE=hosted` for the Coolify database
or `PROFILE=disposable` for synthetic proof only:

| Profile | `C9_DATA_DIR` | `STL_DATA_DIR` |
|---|---|---|
| `hosted` | `/srv/rift-console/data`, with a root-owned `0700` parent | Separate, existing empty directory |
| `disposable` | `/var/tmp/c9-v2b-proof/c9-data` | `/var/tmp/c9-v2b-proof/stl-data` |

Both roots must be existing, canonical absolute paths and disjoint; the disposable proof root and both of its
subdirectories must be root-owned and mode `0700`. At initial bootstrap, pass the exact roots with
`"$V" scripts/bootstrap_hosted.py bootstrap "$PROFILE" --c9-data-dir "$C9_ROOT" --stl-data-dir "$STL_ROOT"`,
where `C9_ROOT` and `STL_ROOT` are the chosen absolute paths. Use `"$V" scripts/bootstrap_hosted.py verify "$PROFILE"`
to check an existing bootstrap without loading. Use `exec` to supply `C9_TARGET_PROFILE`, `C9_DATA_DIR`,
`STL_DATA_DIR`, and the private loader DSN to the child process; do not set or override them by hand. The load
and purge commands reverify the profile, roots, and loader connection.

```sh
# Load an existing build, with or without GRID; no uv required.
"$V" scripts/bootstrap_hosted.py exec "$PROFILE" -- make etl RUN="$V"
# Require an already-built no-GRID input; does not purge files.
"$V" scripts/bootstrap_hosted.py exec "$PROFILE" -- "$V" -m c9data.etl.cli --without-grid
# Destructive licensed-data purge; see Purge below.
"$V" scripts/bootstrap_hosted.py exec "$PROFILE" -- make clean-grid RUN="$V"
```

For synthetic reload and purge checks, follow [verify](../verify/SKILL.md#drive-reload); never use the
`hosted` profile for proof. The private socket fixtures in `verify` do not need either Docker profile.

## Load contract

- `make etl` invokes `$(RUN) -m c9data.etl.cli`; `RUN` defaults to `uv run python`. It takes a finished
  `$C9_DATA_DIR/c9.duckdb` and its registered Parquet inputs, read-only. None are included in the public
  checkout. For an authorized local build, see `dataset`. The loader neither fetches nor writes source files.
  DuckDB views embed absolute Parquet paths, so rebuild the catalog after moving or copying inputs.
- The loader accepts builds with or without GRID. For local targets, use `uv run c9-etl --without-grid` in
  the same scoped environment to require a no-GRID build. This flag does not purge source files.
- One transaction applies forward migrations, reconciles registered storage, loads the complete snapshot and
  checks logical row counts and content before commit. Expect `ETL OK: … tables, … rows verified.` Reloading
  unchanged input preserves logical contents. Primary keys come from the `TableSpec`s; input shape and privacy
  checks still apply at this boundary.
- Read logical relations under `dataset`, including `dataset.v_row_counts` and, only with GRID,
  `dataset.v_grid_games_clean`. GRID source tables, core GRID crosswalk columns and GRID alias rows are isolated
  in `grid`. `c9_etl` stores migration and ownership metadata. Reload touches only registered ETL storage and
  uses `RESTRICT`, not `CASCADE`; an external dependency that blocks a drop or truncate causes failure, not a
  change to the dependent object.

## Keys and source encodings

- Canonical columns use the `dataset.game_id`, `dataset.team_key` and `dataset.champion_id` domains. Bridge
  source game ids with the matching crosswalk column in `core_games`: the canonical `game_id` is the
  Leaguepedia game id; `grid_game_id` and `oe_game_id` are separate source ids. A GRID `game_id` or `character_id`
  is not a canonical key, and `game_number` is not a join key. `team_key` is the Oracle's Elixir team id; map GRID
  team ids via `core_team_aliases` with `source='grid'` and `alias_kind='id'`. Team and champion names and aliases
  are labels, not canonical keys. The loader preserves the crosswalks, rather than inferring them from labels.
- Actual side fields become the `dataset.side` enum: Leaguepedia `1`/`2` → `blue`/`red`, Oracle's Elixir
  `Blue`/`Red` → `blue`/`red`, and GRID/core already use lowercase. `lp_matches.winner` and
  `lp_draft_actions.pb_team_number` are ordinals, not side fields.
- Canonical patch fields are checked with `c9data.patch`, including consistency with any supplied major/minor.
  Raw labels such as `lp_games.patch` and `gptilt_games.patch` are retained; use `lp_games.patch_canonical` or
  `core_games.patch` for canonical joins.

## Purge

`make clean-grid` is destructive. Use it for the licensed-data purge, not routine cleanup or repair. For a
local purge, set the intended absolute, disjoint `C9_DATA_DIR` and `STL_DATA_DIR` and replace `make etl` with
`make clean-grid` in the scoped local loader environment. For private profiles, use the `exec` purge command
above. A missing or unsafe target fails before source-file deletion. An object outside the registered ETL storage
that depends on a `dataset` or `grid` relation (for example, an
`app` view over a GRID crosswalk column) makes the database purge refuse and roll back before any deletion; remove that
dependency first, then rerun. The command commits the PostgreSQL GRID purge first, removes the old catalog, processed GRID
files and manifest, then rebuilds core and DuckDB and reloads without GRID. Expect
`clean-grid OK: … tables, … rows verified without GRID.` The database and filesystem are not one transaction: if the
rebuild or reload fails after the purge commits, the database purge is not rolled back. After fixing the cause, rerun
the same purge command: GRID is already gone from PostgreSQL, so the rerun rebuilds the files and reloads without GRID.
The separate GRID clone and copies outside these managed outputs are untouched. Never use `CASCADE` to force a purge.
See [verify: Drive purge on scratch only](../verify/SKILL.md#drive-purge-on-scratch-only).
