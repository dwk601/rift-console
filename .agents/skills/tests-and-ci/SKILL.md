---
name: tests-and-ci
description: Load when adding or changing tests, hooks, or CI.
---

# Tests and CI

- Few unit tests. Prove behavior at real boundaries, including public commands. No unit tests for implementation details.
- Before adding a test, answer: What observable behavior or contract does it protect? What credible regression fails it? Why doesn't existing coverage already catch that? Does it need a production seam (export, flag, wrapper) no real caller needs? Any missing answer means don't add it.
- Each contract gets one test, at the strongest boundary. Extend an existing case or table instead of adding a near-duplicate. Never add: assertion-free coverage probes, mocks that implement the behavior under test, expected values computed by the code under test, copied fixtures or export lists, source or string greps, private-helper tests, or test-only exports.
- A test that breaks under a behavior-preserving refactor asserts implementation; rewrite it at the real boundary or delete it.
- Bug fix: one regression test at the owning boundary, and it must fail on the pre-fix code.
- While developing, run only the focused test for the change. Run the full suite once before handoff.
- Add a pre-push hook only for format, lint, and typecheck on changed files, and only if that command finishes in under 10 seconds. Do not hook the full suite or a full-repo typecheck. If nothing is that fast, name the CI job here and do not create a hook.
- A red check is fixed at the cause. Read the log and split waiting, setup, and running before changing tests, caches, or runners. Do not re-run it. Do not delete tests to make it faster until that split shows the time is in the tests.
- A skip, path filter, or continue-on-error that hides a real change and reports green fails the run.
- Independent checks run at the same time. The wait is the slowest job. Do not add work to that job if another job can run it.
- Do not switch runners, linters, or typecheckers. Measure this repo first.

## This repo

- Focused: `uv run pytest -q tests/<area>/test_x.py -k <name>`; Go helper: `go test ./internal/dbconn/`. Full:
  `make test` runs Go, UI typecheck and Vitest, and Python. Use only synthetic fixtures, never real source data.
- Python PostgreSQL integration tests require local `initdb`, `postgres`, and `psql` on `PATH` and a short
  `TMPDIR` for Unix socket paths. The harness starts and removes its own private, socket-only clusters. Do not
  use Compose, a running PostgreSQL service, or the normal loader DSN for these tests. If the binaries are
  unavailable or database use is out of scope, report the integration checks as not run.
- Boundary suites: `tests/etl/test_target.py` for target restrictions, `tests/etl/test_mapping.py` for source
  mappings and types, `tests/etl/test_schema.py` for ownership and dependency safety, `tests/etl/test_cli.py`
  for reload and parity, and `tests/common/test_clean_grid.py` for the public purge proof. See `verify` for
  the purge end states.
- The UI runs TypeScript typechecking. No formatter, linter, hook or CI job is configured in this repo.
