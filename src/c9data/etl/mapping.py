"""Route dataset relations to PostgreSQL storage without inferring crosswalks."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from c9data.core import tables as core
from c9data.patch import parse_patch
from c9data.registry import SOURCES, default_registry
from c9data.tables import Column, TableSpec

DATASET_SCHEMA = "dataset"
GRID_SCHEMA = "grid"
ETL_SCHEMA = "c9_etl"

_SIDE = {
    ("lp_games", "winner"): {1: "blue", 2: "red"},
    ("lp_game_players", "side"): {1: "blue", 2: "red"},
    ("lp_draft_actions", "side"): {1: "blue", 2: "red"},
    ("oe_games", "winner_side"): {"Blue": "blue", "Red": "red"},
    ("oe_game_teams", "side"): {"Blue": "blue", "Red": "red"},
    ("oe_game_players", "side"): {"Blue": "blue", "Red": "red"},
    ("core_games", "winner_side"): {"blue": "blue", "red": "red"},
    ("core_game_participants", "side"): {"blue": "blue", "red": "red"},
    ("grid_game_teams", "side"): {"blue": "blue", "red": "red"},
    ("grid_game_players", "side"): {"blue": "blue", "red": "red"},
    ("grid_draft_actions", "side"): {"blue": "blue", "red": "red"},
    ("grid_structure_events", "structure_side"): {"blue": "blue", "red": "red"},
}
_CANONICAL_GAMES = {
    "core_games", "core_game_participants", "lp_games", "lp_game_players", "lp_draft_actions", "gptilt_games",
}
_CANONICAL_PATCH = {
    "core_games": "patch",
    "core_patches": "patch",
    "core_champions": "latest_patch",
    "grid_games": "patch",
    "oe_games": "patch",
    "lp_games": "patch_canonical",
    "lp_matches": "patch_canonical",
    "cdragon_champions": "patch",
    "cdragon_items": "patch",
    "cdragon_perks": "patch",
    "cdragon_perkstyles": "patch",
    "cdragon_summoner_spells": "patch",
}
_PG_TYPES = {
    "string": "text",
    "int": "bigint",
    "float": "double precision",
    "bool": "boolean",
    "timestamp": "timestamp with time zone",
    "date": "date",
}


class MappingError(ValueError):
    pass


def ident(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def qualified(schema: str, name: str) -> str:
    return f"{ident(schema)}.{ident(name)}"


@dataclass(frozen=True)
class Storage:
    schema: str
    spec: TableSpec
    source_check: Literal["grid", "non-grid"] | None = None
    relation_name: str | None = None

    @property
    def name(self) -> str:
        return self.relation_name or self.spec.name

    @property
    def sql_name(self) -> str:
        return qualified(self.schema, self.name)

    @property
    def column_names(self) -> tuple[str, ...]:
        return tuple(self.spec.column_names)


@dataclass(frozen=True)
class TableRoute:
    spec: TableSpec
    destinations: tuple[Storage, ...]
    mode: Literal["direct", "extension", "alias"]


@dataclass(frozen=True)
class DatasetLayout:
    tables: Mapping[str, TableRoute]


def _subset(spec: TableSpec, columns: tuple[Column, ...]) -> TableSpec:
    return TableSpec(spec.name, columns, spec.primary_key, spec.description)


def _route(spec: TableSpec, source: str, *, with_grid: bool) -> TableRoute:
    if source == "grid":
        return TableRoute(spec, (Storage(GRID_SCHEMA, spec),), "direct")
    if spec.name in (core.TEAM_ALIASES.name, core.CHAMPION_ALIASES.name):
        base = Storage(DATASET_SCHEMA, spec, "non-grid", f"{spec.name}_base")
        grid = Storage(GRID_SCHEMA, spec, "grid")
        return TableRoute(spec, (base, grid) if with_grid else (base,), "alias")
    grid_cols = tuple(c for c in spec.columns if core.has_grid(c.name))
    if grid_cols:
        base = Storage(
            DATASET_SCHEMA, _subset(spec, tuple(c for c in spec.columns if not core.has_grid(c.name))),
            relation_name=f"{spec.name}_base",
        )
        if not with_grid:
            return TableRoute(base.spec, (base,), "extension")
        keys = tuple(c for c in spec.columns if c.name in spec.primary_key)
        grid = Storage(GRID_SCHEMA, _subset(spec, (*keys, *grid_cols)))
        return TableRoute(spec, (base, grid), "extension")
    return TableRoute(spec, (Storage(DATASET_SCHEMA, spec),), "direct")


def build_layout(*, with_grid: bool, player_crosswalk: bool = True) -> DatasetLayout:
    registry = default_registry()
    return DatasetLayout({
        spec.name: _route(spec, source, with_grid=with_grid)
        for source in SOURCES
        if with_grid or source != "grid"
        for spec in registry.specs(source)
        if player_crosswalk or spec.name != core.PARTICIPANTS.name
    })


def postgres_type(table: str, column: Column) -> str:
    name = column.name
    if (table, name) in _SIDE:
        return qualified(DATASET_SCHEMA, "side")
    if name == "game_id" and table in _CANONICAL_GAMES:
        return qualified(DATASET_SCHEMA, "game_id")
    if name == "champion_id" or (table, name) == ("cdragon_champions", "id"):
        return qualified(DATASET_SCHEMA, "champion_id")
    if table.startswith("core_") and (name == "team_key" or name.endswith("_team_key")):
        return qualified(DATASET_SCHEMA, "team_key")
    return _PG_TYPES[column.dtype]


def _check_patch(table: str, row: Mapping[str, Any]) -> None:
    field = _CANONICAL_PATCH.get(table)
    if field is None:
        return
    label = row.get(field)
    try:
        patch = parse_patch(label)
    except ValueError as exc:
        raise MappingError(f"{table}.{field}: invalid canonical patch") from exc
    if label is not None and (patch is None or patch.canonical != label):
        raise MappingError(f"{table}.{field}: expected a canonical patch label")
    if field != "latest_patch":
        for name, expected in (("patch_major", patch.major if patch else None),
                               ("patch_minor", patch.minor if patch else None)):
            value = row.get(name)
            if value is not None and value != expected:
                raise MappingError(f"{table}.{name}: inconsistent with {field}")


def route_row(route: TableRoute, row: Mapping[str, Any]) -> tuple[tuple[Storage, tuple[Any, ...]], ...]:
    """Return COPY destinations and values in their column order; missing nullable cells are NULL."""
    table = route.spec.name
    if set(row) - set(route.spec.column_names):
        raise MappingError(f"{table}: row has columns outside the input shape")
    _check_patch(table, row)
    values = {}
    for col in route.spec.columns:
        name = col.name
        value = row.get(name)
        if value is None and (not col.nullable or name in route.spec.primary_key):
            raise MappingError(f"{table}.{name}: required value is missing")
        sides = _SIDE.get((table, name))
        if sides is not None and value is not None:
            if (type(value) is not (int if col.dtype == "int" else str)) or value not in sides:
                raise MappingError(f"{table}.{name}: invalid side")
            value = sides[value]
        values[name] = value

    base, *extra = route.destinations
    if route.mode == "alias" and values["source"] == "grid":
        if not extra:
            raise MappingError(f"{table}: GRID alias in a no-GRID input")
        destinations = extra
    elif route.mode == "extension" and extra and any(
        values[name] is not None for name in extra[0].column_names if name not in route.spec.primary_key
    ):
        destinations = [base, *extra]
    else:
        destinations = [base]
    return tuple((storage, tuple(values[n] for n in storage.column_names)) for storage in destinations)
