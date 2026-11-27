---
name: verify
description: Load before claiming a change works. Verify dataset, ETL reload and GRID purge behavior at their public boundaries, and report the observed results.
---

# Verify

## Launch and doctor

- Dataset: nothing to launch. A public checkout has no local catalog or source data. Use the synthetic
  pipeline suites to prove validation. For an existing authorized local build, open `c9.duckdb` read-only;
  dataset validation checks the current inputs rather than comparing them with tracked counts.
- ETL: use the dedicated local Compose stack in `etl`. The ready signal is a healthy `postgres` service;
  a successful load separately reports `ETL OK: … tables, … rows verified.` Keep the loader DSN out of output.

## Drive reload

Run `uv run pytest -q tests/etl/test_cli.py` with the local PostgreSQL binaries described in `tests-and-ci`.
The tests invoke `make etl` and `uv run c9-etl` against a private scratch cluster, not the Compose stack. Check counts and content against the synthetic input, a repeat
with unchanged logical contents and source files, and a no-GRID reload that preserves the app sentinel. A
rejected input must not replace the last committed snapshot.

## Drive purge on scratch only

Run `uv run pytest -q tests/common/test_clean_grid.py`. Exercise the public `make clean-grid` target with an
owned scratch root outside Git and a disposable local database; never use a populated worktree data root or the
normal `c9` database for this proof. Set absolute `C9_DATA_DIR` and `STL_DATA_DIR`; build the synthetic Parquet
and `c9.duckdb` in scratch so every catalog view points to its own absolute Parquet paths, not to another build.
Load a GRID-bearing snapshot and seed an unrelated `app` row before checking these outcomes:

- **Missing target:** invoke with `C9_POSTGRES_DSN` unset. Expect nonzero exit before deletion; the GRID Parquet,
  manifest and existing catalog must remain. Do not accept a failure after deletion as proof.
- **Dependency safety:** add an external dependency (for example, an `app` view over a GRID crosswalk
  column). Expect failure before deletion, not a cascade. Read back the dependent object, the last committed
  PostgreSQL snapshot and the intact source files.
- **Success:** confirm the processed GRID directory and manifest are gone. DuckDB and PostgreSQL no longer
  expose GRID relations, core GRID columns, the clean GRID view or GRID alias rows. Read back non-GRID counts
  and the unchanged `app` row; exit status alone is not proof.

## Evidence and cleanup

Report commands, exit status and safe counts or assertions in the handoff. Do not save logs, print the DSN or
share GRID rows. Stop only processes you started and remove only your owned scratch inputs and disposable test
DB/role; the fixtures own their DB teardown. Never use `make clean-grid` or `--refresh` fetches as cleanup.

## Features

`features/README.md`
