# C9 hackathon: League of Legends AI coach

**Is:** an AI macro scouting and draft management system for League of Legends pro teams (Cloud9 x JetBrains
"Sky's The Limit" 2026 hackathon).
**State:** the Python 3.12 dataset pipeline (`uv`, `src/c9data`, `make all`) and dedicated local PostgreSQL ETL
(`make etl`) back the local Rift Console app (`cmd/rift-console`, `web`).
**Is not:** a VALORANT tool (the GRID starter has VALORANT; never touch it), a ranked/solo-queue tool (the data is
pro play only: LCK 2025-2026 plus LCK teams at First Stand, MSI and Worlds), a data redistribution, or anything
that profiles real people.

## Gotchas

- **GRID is licensed for this hackathon only.** Never commit, publish or share GRID data, ids or derivatives. Do
  not use it after the hackathon, for commercial use, or to train a model that is kept or shared. `make clean-grid`
  covers the processed dataset and ETL-managed PostgreSQL storage, not the separate GRID clone or any other copies.
  See the `etl` skill before running it.
- **The public checkout has no local dataset.** Use synthetic fixtures for examples and tests. In an authorized
  local build, use `v_grid_games_clean` for event-level macro analysis and Oracle's Elixir for available per-game
  snapshots; no event-level data is implied by the presence of a game in `core_games`.
- **Join on keys, never on names.** Use the `core_games` crosswalk for source game ids, `team_key` for teams, and
  `champion_id` for champions. Team names are labels; GRID `game_number` is an ordinal, not a key. See `etl` for
  the canonical PostgreSQL types and source fields that intentionally keep their original meaning.
- **The draft is hard fearless.** Within a match, a champion that either team has picked cannot be picked again.
  Draft order and draft tables are in the `draft` skill.

## Commands

`make test` runs `make test-go`, `make test-ui` (typecheck and Vitest), and the Python suite (including private
socket-only PostgreSQL fixtures); see `tests-and-ci`. Install UI dependencies with `npm --prefix web ci`.
`make build` creates `bin/rift-console` and `web/dist`; run `./bin/rift-console` from the repo root to serve the UI
and API on one free loopback port. Startup requires separately provisioned local PostgreSQL runtime access.
For hosted mode, run `./bin/rift-console -hosted -port <port> -public-origin <https-origin>` behind an ingress
that terminates TLS and preserves `Host`; do not expose the backend listener directly. Supply `C9_BASIC_AUTH_USER`,
`C9_BASIC_AUTH_PASSWORD`, and `C9_HOSTED_POSTGRES_DSN` through the process environment.
`make dev-api` prints its chosen port; pass it to `make dev-ui API_PORT=<printed port>` and open the Vite URL.
`make build` and `make dev-ui` fetch pinned public art by default; set `RIFT_ASSET_DIR` to explicitly use an
approved local Open Design asset directory instead.
`python3 -B scripts/build_image.py` builds and verifies an untagged local image from committed inputs and cached
Go/npm dependencies. Use `--assets <directory>` to opt out of the public art fetch. The Feature Map tour is off by
default: `--feature-map` includes it, and `VITE_DEMO_FEATURES=true` does the same for `make build` and `make dev-ui`
(any other value fails the build). Set `RIFT_IMAGE` to the verified image ID and `C9_PUBLIC_ORIGIN` to the HTTPS ingress
origin, then run `docker compose --env-file /dev/null -f compose.app.yaml up --no-build --pull never app`
with the hosted credentials and DSN already in the process environment. This runs just the gated app on `127.0.0.1:8080` with no DB or data mount.
`make etl` loads an existing build into the dedicated local PostgreSQL target; see `etl` for startup and secret handling.
`make validate` checks a local build and writes its ignored manifest. `uv run python scripts/validate.py --git-only`
checks the Git index without a processed dataset. `make docs` regenerates and checks the schema-only data
dictionary without local inputs. Pipeline details are in `dataset`.

## Rules

| Rule | Enforced by |
|---|---|
| No GRID file, id or derivative is tracked | `src/c9data/gitguard.py` via `scripts/validate.py --git-only` (`tests/common/test_gitguard.py`) |
| No raw or derived data is tracked, including sample CSVs and manifests | `src/c9data/gitguard.py`, `.gitignore`; `data/samples/ATTRIBUTION.md` is a notice, not an export |
| No `docs/` directory; agent knowledge lives in `.agents/skills/` | `src/c9data/gitguard.py` (`check_paths`) |
| The GRID clone stays outside every git tree | `src/c9data/paths.py` (`tests/common/test_paths.py`) |
| No personal-data columns (PUUID, real name, birth, nationality, socials, links) | `src/c9data/privacy.py` at `write_table` and ETL input validation (`tests/common/test_tables.py`, `tests/etl/test_cli.py`) |
| Leaguepedia: allow-listed fields only, no player pages, one process, at least 3 s apart, cached | `src/c9data/sources/leaguepedia/fields.py`, `src/c9data/http.py` (`tests/leaguepedia/test_cargo.py`, `tests/common/test_http.py`) |
| Generate the data dictionary from TableSpecs only; keep counts and crosswalk summaries local | `make docs`, `scripts/render_docs.py --check`, and ignored runtime outputs (`tests/docs/test_render_docs.py`, `tests/docs/test_make_samples.py`) |
| Parse canonical patch fields with `c9data.patch`; preserve raw source labels | ETL `mapping.py` validates canonical labels and their supplied components (`tests/common/test_patch.py`, `tests/etl/test_mapping.py`) |
| ETL and GRID purge use only the dedicated local PostgreSQL loader target | `src/c9data/etl/target.py` DSN, role, privilege and bootstrap-marker guards (`tests/etl/test_target.py`, `tests/common/test_clean_grid.py`) |
| Driver diagnostics and DSNs never reach process output | `src/c9data/dbconn.py` `quiet_driver` and `connect`, `internal/dbconn` sentinel errors (`tests/etl/test_db_diagnostics.py`, `internal/dbconn/dbconn_test.go`) |
| The app-store integration test uses a test-scoped synthetic DSN for its own private Unix socket, never a supplied DB target or a DSN command-line argument | `internal/appstore/postgres_integration_test.go` |
| Reload only registered ETL storage, never cascading into app objects | ETL `schema.py` ownership registry and `RESTRICT` operations (`tests/etl/test_schema.py`) |
| `make clean-grid` removes GRID from the processed dataset, DuckDB and ETL-managed PostgreSQL | `scripts/clean_grid.py` and no-GRID reload (`tests/common/test_clean_grid.py`) |
| GRID is judge-only for the hackathon: no commercial use or shared or kept trained models. The Go server owns the hosted cutoff and refuses content on every route from `2027-02-03T23:00:00Z` inclusive. Purge managed GRID data with `make clean-grid` and handle the separate clone and other copies separately. | `cmd/rift-console/hosted_expiry_test.go` verifies the hosted cutoff; judging access, other uses, and performing the purge are operator responsibilities (`etl` and `verify`). |
| Join on `game_id` / `team_key` / `champion_id`, never on names or GRID `game_number` | ETL domains distinguish canonical columns from source ids and labels (`migrations/002_types.sql`, `tests/etl/test_mapping.py`); query joins remain judgment |
| Convert side fields to blue/red at the ETL boundary, not draft/match ordinals | `dataset.side` enum and explicit ETL mapping (`tests/etl/test_mapping.py`, `tests/etl/test_cli.py`) |
| The draft engine enforces the 20-step order and hard fearless per series | `internal/draft/draft_test.go` |
| Use Solid and `@ui-sdk/solid`, not React or shadcn/ui | `web/tests/architecture.test.ts` checks the lockfile (only Vitest's dev-only `react-is` helper is allowed) |
| Use the shared `loadChampionAssets` and `RoleIcon` in `web/src/features/draft/DraftArt.tsx`; migrate route callers when changing those exports | `make test-ui` typechecks actual callers and exercises the integrated routes in `web/tests/shell.test.tsx` |
| The Go backend reads game data from PostgreSQL via `dbconn`, never from DuckDB or Parquet; hosted pools require the env-supplied `c9_runtime` login, reject role-changing startup options, and verify `current_user` and `session_user` | `dbconn.OpenRuntime`, `dbconn.OpenHostedRuntime`, and `cmd/rift-console/architecture_test.go` |
| Bind IPv4 loopback by default. Explicit hosted mode requires Basic auth on every route and a fixed HTTPS authority without trusting forwarded headers. Reject other browser origins at the API in both modes | `cmd/rift-console/hosted_test.go`, `cmd/rift-console/http_test.go`, and `web/tests/dev-proxy.test.ts` |
| Fetch only pinned, allowlisted public art by default; copy allowlisted Open Design art only on explicit override. Never track generated assets. | `web/scripts/fetch-assets.mjs` (`web/tests/fetch-assets.test.ts`), `web/scripts/copy-assets.mjs`, `web/.gitignore`, and `scripts/inspect_image.py` |
| Route screens share champion catalog loading and role icons rather than keeping their own parsers or filename maps. | `web/src/features/draft/DraftArt.tsx`, exercised through Scouting, Head to Head, and Player Brief in `make test-ui` |
| Delta signs and colors come from the printed (rounded) value, so a delta that prints as zero is unsigned | `web/tests/scouting.test.tsx`, `web/tests/compare.test.tsx`, `web/tests/league.test.tsx` |
| The app footer credits Riot Games Data Dragon, lolesports and CommunityDragon and carries the Riot trademark notice | `web/tests/shell.test.tsx` |
| The Feature Map is off unless `--feature-map` (image) or `VITE_DEMO_FEATURES=true` (web) is set; the image build environment is an allowlist | `tests/image/test_build_environment.py`, `web/tests/vite-config.test.ts`, `web/tests/shell.test.tsx` |
| No model, provider or AI feature is chosen until the user sets the AI concept | judgment |
| League of Legends only, no VALORANT | judgment |

## Standing rules

- Write clean code: clear names, small focused functions, no dead code or speculative abstractions.
- Never save docs or plans to the repo (no README additions, docs/, plan files, decision logs, or summaries) unless the user explicitly asks.
- When the user corrects you, fix it and add a rule-table row. If the row already exists and says `judgment`, propose enforcement in the same change: architecture or types > lint whose error names the replacement > behavior test. Prune rows whose mistake can no longer happen.
- No workarounds and no comments that justify one. Fix the root cause or stop and report. Comments only for external constraints the code cannot express.
- Migrate callers, then delete the old path. Agents copy whatever exists.
- A required check lives in a type, lint, hook, or CI job. A line in this file is not a check. Do not write "remember to lint."
- Prove behavior at the public command or app boundary with the `verify` skill. Attach evidence to the handoff, not the repo.

## Skills (`.agents/skills/`)

| Skill | Load when |
|---|---|
| `dataset` | changing or querying the pipeline, sources, tables, joins, patches, or `c9.duckdb` |
| `etl` | loading the c9 dataset into Postgres, or changing the Postgres schema or reload/purge behavior |
| `draft` | doing any pick/ban, draft order, fearless or draft-board work |
| `macro-scouting` | doing team scouting, objectives, map events, timelines, or the 10/15/20/25 snapshots |
| `verify` | before claiming any change works |
| `tests-and-ci` | adding or changing tests, hooks, or CI |
| `ui-sdk` (user-level) | building UI with `@ui-sdk/*`; also read `web/node_modules/@ui-sdk/solid/docs/llms.txt` |

## Maintain

Prune instead of append. Point instead of copy. Each rule lives in one place.
