create table c9_etl.migrations (
    version integer primary key
);

create table c9_etl.objects (
    schema_name text not null,
    object_name text not null,
    kind text not null check (kind in ('r', 'v', 'd', 'e')),
    object_oid oid not null,
    primary key (schema_name, object_name, kind)
);

insert into c9_etl.objects values
    ('c9_etl', 'migrations', 'r', 'c9_etl.migrations'::regclass::oid),
    ('c9_etl', 'objects', 'r', 'c9_etl.objects'::regclass::oid);
