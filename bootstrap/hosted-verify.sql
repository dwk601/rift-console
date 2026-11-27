BEGIN READ ONLY;
SET LOCAL search_path TO pg_catalog, pg_temp;
SET LOCAL statement_timeout TO '5s';

DO $verify$
DECLARE
    loader record;
    db record;
BEGIN
    SELECT * INTO STRICT db FROM pg_database WHERE datname = 'c9';
    SELECT * INTO STRICT loader FROM pg_authid WHERE rolname = 'c9_etl';
    IF NOT loader.rolcanlogin OR loader.rolinherit OR loader.rolsuper OR loader.rolcreatedb
       OR loader.rolcreaterole OR loader.rolreplication OR loader.rolbypassrls
       OR loader.rolpassword IS NULL OR loader.rolpassword NOT LIKE 'SCRAM-SHA-256$%'
       OR (loader.rolvaliduntil IS NOT NULL AND loader.rolvaliduntil <> 'infinity'::timestamptz)
       OR EXISTS (SELECT FROM pg_auth_members WHERE member = loader.oid OR roleid = loader.oid)
       OR EXISTS (SELECT FROM pg_db_role_setting WHERE setrole = loader.oid)
       OR NOT has_database_privilege(loader.oid, db.oid, 'CONNECT')
       OR has_database_privilege(loader.oid, db.oid, 'CREATE,TEMPORARY,CONNECT WITH GRANT OPTION')
       OR EXISTS (SELECT FROM aclexplode(coalesce(db.datacl, acldefault('d', db.datdba))) WHERE grantee = 0)
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'c9_target' AND nspowner = 'postgres'::regrole)
       OR has_schema_privilege(loader.oid, 'c9_target', 'CREATE,USAGE WITH GRANT OPTION')
       OR has_schema_privilege(loader.oid, 'public', 'USAGE,CREATE')
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname = 'app' AND has_schema_privilege(loader.oid, oid, 'USAGE,CREATE'))
       OR NOT EXISTS (SELECT FROM pg_proc WHERE oid = to_regprocedure('c9_target.identity_matches()')
                      AND proowner = 'postgres'::regrole AND prosecdef AND prorettype = 'boolean'::regtype
                      AND proconfig = ARRAY['search_path=pg_catalog, pg_temp']
                      AND has_function_privilege(loader.oid, oid, 'EXECUTE')
                      AND NOT has_function_privilege(loader.oid, oid, 'EXECUTE WITH GRANT OPTION'))
       OR (SELECT count(*) FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
           WHERE n.nspname = 'c9_target' AND c.relname IN ('marker', 'etl_namespaces')
           AND c.relkind = 'r' AND c.relowner = 'postgres'::regrole AND NOT c.relrowsecurity
           AND has_table_privilege(loader.oid, c.oid, 'SELECT')
           AND NOT has_table_privilege(loader.oid, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION')
           AND NOT has_any_column_privilege(loader.oid, c.oid, 'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION')) <> 2 THEN
        RAISE EXCEPTION 'private bootstrap identity or loader boundary does not verify';
    END IF;
    IF (SELECT count(*) FROM c9_target.marker) <> 1 OR NOT c9_target.identity_matches()
       OR (SELECT count(*) FROM c9_target.etl_namespaces) <> 3
       OR (SELECT array_agg(m.schema_name ORDER BY m.schema_name)
           FROM c9_target.etl_namespaces AS m JOIN pg_namespace AS n ON n.oid = m.schema_oid AND n.nspname = m.schema_name
           WHERE n.nspowner = 'postgres'::regrole AND has_schema_privilege(loader.oid, n.oid, 'CREATE')
           AND has_schema_privilege(loader.oid, n.oid, 'USAGE')
           AND NOT has_schema_privilege(loader.oid, n.oid, 'CREATE WITH GRANT OPTION,USAGE WITH GRANT OPTION'))
          IS DISTINCT FROM ARRAY['c9_etl', 'dataset', 'grid'] THEN
        RAISE EXCEPTION 'private bootstrap database or storage identity changed';
    END IF;
END
$verify$;

SELECT json_build_array(version, profile, resource, destination, container_name, network_name, volume_name, mount_path,
                        c9_data_dir, stl_data_dir)
FROM c9_target.marker;
COMMIT;
