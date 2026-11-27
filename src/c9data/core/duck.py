"""Build ``$C9_DATA_DIR/c9.duckdb``: one view per processed parquet, ``v_row_counts`` and ``v_grid_games_clean``.

The file holds views only. Parquet paths are absolute (relative paths break when the working directory
changes) and the file is regenerated from scratch on every build (temp file, then atomic replace).
"""

from __future__ import annotations

import os
import re
import uuid
from collections.abc import Callable
from pathlib import Path

import duckdb

DB_NAME = "c9.duckdb"
GRID_RE = re.compile(r"(^|_)grid(_|$)", re.IGNORECASE)

# GRID games usable for analysis: finished, 10 players with a character, valid series, picks and winner agree
# with Leaguepedia (the checks that detect the known-bad games by rule).
GRID_CLEAN_SQL = """
create view v_grid_games_clean as
select g.*, c.game_id as lp_game_id, c.blue_team_key, c.red_team_key, c.winner_team_key, c.grid_time_delta_s
from grid_games g
join core_games c on c.grid_game_id = g.game_id
where g.finished
  and g.n_players_with_character = 10
  and g.series_valid
  and c.grid_picks_agree
  and c.grid_winner_agree
"""


def _q(path: Path) -> str:
    return "'" + str(path).replace("'", "''") + "'"


def parquet_files(processed: Path, *, with_grid: bool) -> list[Path]:
    files = []
    for f in sorted(processed.glob("*/*.parquet")):
        if f.name.startswith("."):
            continue
        if not with_grid and (GRID_RE.search(f.parent.name) or GRID_RE.search(f.stem)):
            continue
        files.append(f)
    return files


def build_duckdb(
    c9_dir: Path, *, with_grid: bool = True, out: Callable[[str], None] = lambda s: None
) -> dict[str, int]:
    """Write c9.duckdb; returns {view name: row count}."""
    c9_dir = c9_dir.resolve()
    processed = c9_dir / "processed"
    files = parquet_files(processed, with_grid=with_grid)
    if not files:
        raise RuntimeError(f"no parquet files under {processed}")
    names = [f.stem for f in files]
    if len(set(names)) != len(names):
        raise RuntimeError("two parquet files share a table name")
    c9_dir.mkdir(parents=True, exist_ok=True)
    final = c9_dir / DB_NAME
    tmp = c9_dir / f".{DB_NAME}.{uuid.uuid4().hex}.tmp"
    try:
        with duckdb.connect(str(tmp)) as con:
            for f in files:
                con.execute(f"create view {f.stem} as select * from read_parquet({_q(f)})")
            union = " union all ".join(f"select '{n}' as table_name, count(*) as row_count from {n}" for n in names)
            con.execute(f"create view v_row_counts as {union}")
            has = set(names)
            if with_grid and {"grid_games", "core_games"} <= has:
                con.execute(GRID_CLEAN_SQL)
            counts = {t: n for t, n in con.execute("select table_name, row_count from v_row_counts").fetchall()}
        os.replace(tmp, final)
    finally:
        tmp.unlink(missing_ok=True)
        Path(str(tmp) + ".wal").unlink(missing_ok=True)
    out(f"{final}: {len(counts)} views over parquet" + (", v_grid_games_clean" if with_grid and "grid_games" in has else ""))
    return counts
