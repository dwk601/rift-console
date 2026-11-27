"""Apply forward migrations and prepare PostgreSQL storage for a transactional reload."""

from __future__ import annotations

from importlib.resources import files
from typing import Any

from c9data.etl.mapping import (
    DATASET_SCHEMA,
    ETL_SCHEMA,
    GRID_SCHEMA,
    DatasetLayout,
    Storage,
    TableRoute,
    build_layout,
    ident,
    postgres_type,
    qualified,
)
from c9data.etl.target import TargetError, verify_storage_namespaces


class SchemaError(RuntimeError):
    pass


class ExternalDependencyError(SchemaError):
    pass


Object = tuple[str, str, str]  # schema, name, PostgreSQL kind
_METADATA = {(ETL_SCHEMA, name, "r") for name in ("objects", "migrations")}
_COUNTS = "v_row_counts"
_CLEAN = "v_grid_games_clean"
_CATALOG_SQL = """
with loader as (
    select oid from pg_catalog.pg_roles where rolname = current_user
), namespaces as (
    select oid, nspname::text as name
    from pg_catalog.pg_namespace where nspname in ('c9_etl', 'dataset', 'grid')
)
select n.name, c.relname::text, c.relkind::text, c.oid, c.relowner = (select oid from loader)
from pg_catalog.pg_class c join namespaces n on n.oid = c.relnamespace
where c.relkind not in ('i', 'I')
union all
select n.name, t.typname::text, t.typtype::text, t.oid, t.typowner = (select oid from loader)
from pg_catalog.pg_type t join namespaces n on n.oid = t.typnamespace
where t.typtype in ('d', 'e')
"""


def create_table_sql(storage: Storage) -> str:
    spec = storage.spec
    columns = [
        f"{ident(c.name)} {postgres_type(spec.name, c)}" + (" not null" if not c.nullable else "")
        for c in spec.columns
    ]
    columns.append("primary key (" + ", ".join(map(ident, spec.primary_key)) + ")")
    if storage.source_check is not None:
        op = "=" if storage.source_check == "grid" else "<>"
        columns.append(f"check (source {op} 'grid')")
    return f"create table {storage.sql_name} (" + ", ".join(columns) + ")"


def _select(route: TableRoute) -> str:
    base, *extra = route.destinations
    names = ", ".join(map(ident, route.spec.column_names))
    select = f"select {names} from {base.sql_name}"
    if not extra:
        return select
    (grid,) = extra
    if route.mode == "alias":
        return f"{select} union all select {names} from {grid.sql_name}"
    columns = ", ".join(
        ("b." if name in base.column_names else "g.") + ident(name) for name in route.spec.column_names
    )
    keys = ", ".join(map(ident, route.spec.primary_key))
    return f"select {columns} from {base.sql_name} b left join {grid.sql_name} g using ({keys})"


def _logical_views(layout: DatasetLayout) -> dict[str, str]:
    views = {
        name: _select(route) for name, route in layout.tables.items()
        if route.mode != "direct" or route.destinations[0].schema != DATASET_SCHEMA
    }
    if "grid_games" in layout.tables:
        views[_CLEAN] = """
select g.*, c.game_id as lp_game_id, c.blue_team_key, c.red_team_key, c.winner_team_key, c.grid_time_delta_s
from dataset.grid_games g
join dataset.core_games c on c.grid_game_id = g.game_id
where g.finished and g.n_players_with_character = 10 and g.series_valid
  and c.grid_picks_agree and c.grid_winner_agree
"""
    views[_COUNTS] = " union all ".join(
        f"select '{name}'::text as table_name, count(*) as row_count from {qualified(DATASET_SCHEMA, name)}"
        for name in sorted(layout.tables)
    )
    return views


def _catalog(cursor: Any) -> dict[Object, tuple[int, bool]]:
    cursor.execute(_CATALOG_SQL)
    return {(schema, name, kind): (oid, owner) for schema, name, kind, oid, owner in cursor.fetchall()}


def _refuse_unregistered(catalog: dict[Object, tuple[int, bool]], owned: set[Object]) -> None:
    for schema, name, _ in sorted(catalog.keys() - owned):
        if schema in (ETL_SCHEMA, GRID_SCHEMA):
            raise SchemaError(f"unregistered object in dedicated ETL storage: {schema}.{name}")


def _verify_registry(cursor: Any, catalog: dict[Object, tuple[int, bool]]) -> set[Object]:
    if any(key not in catalog or not catalog[key][1] for key in _METADATA):
        raise SchemaError("ETL registry tables are missing or not owned by the loader role")
    cursor.execute("select schema_name, object_name, kind, object_oid from c9_etl.objects")
    registered = {(schema, name, kind): oid for schema, name, kind, oid in cursor.fetchall()}
    owned = set(registered)
    if not _METADATA <= owned:
        raise SchemaError("ETL registry is incomplete")
    for key, oid in registered.items():
        if catalog.get(key) != (oid, True):
            schema, name, _ = key
            raise SchemaError(f"managed object changed outside the ETL: {schema}.{name}")
    _refuse_unregistered(catalog, owned)
    return owned


def _migrate(cursor: Any) -> set[Object]:
    catalog = _catalog(cursor)
    owned = set()
    installed = []
    if _METADATA & catalog.keys():
        owned = _verify_registry(cursor, catalog)
        cursor.execute("select version from c9_etl.migrations order by version")
        installed = [version for (version,) in cursor.fetchall()]
        if not installed:
            raise SchemaError("ETL migration history is empty for an existing registry")
    else:
        _refuse_unregistered(catalog, owned)
    migrations = sorted(
        (p for p in files("c9data.etl").joinpath("migrations").iterdir() if p.name.endswith(".sql")),
        key=lambda p: p.name,
    )
    versions = [int(p.name.split("_", 1)[0]) for p in migrations]
    if not versions or len(set(versions)) != len(versions) or versions[:len(installed)] != installed:
        raise SchemaError("database migration history does not match this ETL version")
    for version, migration in zip(versions[len(installed):], migrations[len(installed):]):
        cursor.execute(migration.read_text(encoding="utf-8"))
        cursor.execute("insert into c9_etl.migrations (version) values (%s)", (version,))
    if len(installed) != len(versions):
        return _verify_registry(cursor, _catalog(cursor))
    return owned


def _register(cursor: Any, obj: Object) -> None:
    schema, name, _ = obj
    cursor.execute(
        "insert into c9_etl.objects values (%s, %s, %s, %s::regclass::oid)",
        (*obj, qualified(schema, name)),
    )


def _drop(cursor: Any, obj: Object) -> None:
    schema, name, kind = obj
    relation = "view" if kind == "v" else "table"
    cursor.execute(f"drop {relation} {qualified(schema, name)} restrict")
    cursor.execute("delete from c9_etl.objects where (schema_name, object_name, kind) = (%s, %s, %s)", obj)


def _set_view(cursor: Any, name: str, select: str, *, replace: bool) -> None:
    sql_name = qualified(DATASET_SCHEMA, name)
    cursor.execute(f"{'create or replace' if replace else 'create'} view {sql_name} as {select}")
    if not replace:
        _register(cursor, (DATASET_SCHEMA, name, "v"))


def _reconcile(cursor: Any, layout: DatasetLayout, owned: set[Object]) -> list[Storage]:
    tables = {(s.schema, s.name, "r"): s for route in layout.tables.values() for s in route.destinations}
    views = _logical_views(layout)
    old_tables = {obj for obj in owned - _METADATA if obj[2] == "r"}
    old_views = {name for schema, name, kind in owned if schema == DATASET_SCHEMA and kind == "v"}
    if old_tables == tables.keys() and old_views == views.keys():
        return list(tables.values())

    shrinking_views = {
        name for name, route in layout.tables.items()
        if route.mode == "extension" and (GRID_SCHEMA, name, "r") in old_tables - tables.keys()
    }
    drop_views = (old_views - views.keys()) | shrinking_views
    if drop_views and _COUNTS in old_views:
        _set_view(cursor, _COUNTS, "select null::text as table_name, null::bigint as row_count where false", replace=True)
    for name in sorted(drop_views, key=lambda n: (n != _CLEAN, n)):
        _drop(cursor, (DATASET_SCHEMA, name, "v"))

    for obj, storage in tables.items():
        if obj not in old_tables:
            cursor.execute(create_table_sql(storage))
            _register(cursor, obj)
    for name, select in views.items():
        _set_view(cursor, name, select, replace=name in old_views - drop_views)
    for obj in sorted(old_tables - tables.keys()):
        _drop(cursor, obj)
    return list(tables.values())


def lock_storage(db: Any, *, session: bool = False) -> None:
    """Serialize readers of the reload source with storage changes in this database."""
    func = "pg_advisory_lock" if session else "pg_advisory_xact_lock"
    db.execute(f"select pg_catalog.{func}(pg_catalog.hashtext('c9data.etl.prepare_reload'), 1)")


def _prepare_storage(cursor: Any) -> set[Object]:
    conn = cursor.connection
    if conn.autocommit and conn.info.transaction_status.name == "IDLE":
        raise SchemaError("storage changes require a PostgreSQL transaction")
    cursor.execute("set local search_path to pg_catalog, pg_temp")
    lock_storage(cursor)
    try:
        verify_storage_namespaces(cursor)
    except TargetError as exc:
        raise SchemaError(str(exc)) from exc
    return _migrate(cursor)


def _refuse_external_dependencies(cursor: Any) -> None:
    cursor.execute("""
        with managed as (
            select object_oid as oid from c9_etl.objects
            where schema_name in ('dataset', 'grid') and kind in ('r', 'v')
        )
        select exists (
            select from pg_depend d
            left join pg_rewrite r on d.classid = 'pg_rewrite'::regclass and r.oid = d.objid
            where d.refclassid = 'pg_class'::regclass and d.refobjid in (select oid from managed)
              and (d.classid = 'pg_proc'::regclass or r.ev_class not in (select oid from managed))
            union all
            select from pg_constraint where contype = 'f' and confrelid in (select oid from managed)
              and conrelid not in (select oid from managed)
            union all
            select from pg_trigger where not tgisinternal and tgrelid in (select oid from managed)
            union all
            select from pg_inherits where inhparent in (select oid from managed)
               or inhrelid in (select oid from managed)
        )
    """)
    if cursor.fetchone()[0]:
        raise ExternalDependencyError("Remove external dependencies on ETL storage before purging GRID.")


def _grant_runtime_reads(cursor: Any) -> None:
    provisioned = cursor.execute("""
        select c.relowner = 'postgres'::regrole and c.relkind = 'r',
               p.proowner = 'postgres'::regrole and p.prokind = 'f' and not p.prosecdef
        from pg_class c
        left join pg_proc p on p.oid = to_regprocedure('c9_target.grant_runtime_dataset_select()')
        where c.oid = to_regclass('c9_target.app_runtime')
    """).fetchone()
    if provisioned is None:
        return
    if provisioned != (True, True):
        raise SchemaError("Invalid runtime provisioning marker or dataset grant function.")
    cursor.execute("select c9_target.grant_runtime_dataset_select()")


def purge_grid(cursor: Any) -> None:
    """Drop GRID storage and logical columns without emptying non-GRID tables."""
    owned = _prepare_storage(cursor)
    _refuse_external_dependencies(cursor)
    _reconcile(cursor, build_layout(with_grid=False), owned)
    _grant_runtime_reads(cursor)


def prepare_reload(cursor: Any, layout: DatasetLayout) -> None:
    """Migrate, reconcile and empty storage. COPY and commit must use the same transaction."""
    storage = _reconcile(cursor, layout, _prepare_storage(cursor))
    _grant_runtime_reads(cursor)
    names = ", ".join(f"only {s.sql_name}" for s in storage)
    cursor.execute(f"truncate table {names} restrict")
