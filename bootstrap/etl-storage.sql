-- One-time storage bootstrap for an existing target.sql database. No tables or rows are moved.
BEGIN;
SET LOCAL search_path TO pg_catalog, pg_temp;

DO $bootstrap$
DECLARE
    db name := current_database();
    loader name := CASE WHEN db = 'c9' THEN 'c9_etl' ELSE db END;
BEGIN
    IF current_user <> 'postgres' OR session_user <> 'postgres'
       OR inet_server_addr() IS NOT NULL OR current_setting('port') <> '55432'
       OR (db <> 'c9' AND db !~ '^c9_etl_test_[0-9a-f]{32}$')
       OR NOT EXISTS (SELECT FROM pg_database WHERE datname = db AND datdba = 'postgres'::regrole)
       OR NOT EXISTS (
           SELECT FROM pg_roles AS r
           WHERE rolname = loader AND rolcanlogin
             AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
             AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
             AND NOT has_database_privilege(r.oid, db, 'CREATE,TEMPORARY')
       )
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'app' AND nspowner = 'c9_app'::regrole)
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'dataset' AND nspowner = loader::regrole)
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'c9_target' AND nspowner = 'postgres'::regrole)
       OR NOT EXISTS (SELECT FROM pg_class WHERE oid = to_regclass('c9_target.marker')
                      AND relkind = 'r' AND relowner = 'postgres'::regrole) THEN
        RAISE EXCEPTION 'storage bootstrap requires the original dedicated local ETL target';
    END IF;
    IF ARRAY(SELECT version FROM c9_target.marker) <> ARRAY['c9-etl-local-v1'] THEN
        RAISE EXCEPTION 'storage bootstrap requires the original dedicated local ETL marker';
    END IF;

    CREATE SCHEMA c9_etl;
    CREATE SCHEMA grid;
    ALTER SCHEMA dataset OWNER TO postgres;
    EXECUTE format('GRANT USAGE, CREATE ON SCHEMA dataset, c9_etl, grid TO %I', loader);

    CREATE TABLE c9_target.etl_namespaces (
        schema_name text PRIMARY KEY,
        schema_oid oid NOT NULL
    );
    INSERT INTO c9_target.etl_namespaces
        SELECT nspname, oid FROM pg_namespace WHERE nspname IN ('dataset', 'c9_etl', 'grid');
    EXECUTE format('GRANT SELECT ON c9_target.etl_namespaces TO %I', loader);
END
$bootstrap$;
COMMIT;
