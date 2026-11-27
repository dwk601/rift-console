DO $target$
DECLARE
    db name := current_database();
    loader name := CASE WHEN db = 'c9' THEN 'c9_etl' ELSE db END;
BEGIN
    IF current_user <> 'postgres' OR session_user <> 'postgres'
       OR inet_server_addr() IS NOT NULL OR current_setting('port') <> '55432'
       OR (db <> 'c9' AND db !~ '^c9_etl_test_[0-9a-f]{32}$')
       OR NOT EXISTS (SELECT FROM pg_database WHERE datname = db AND datdba = 'postgres'::regrole)
       OR NOT EXISTS (
           SELECT FROM pg_roles r WHERE rolname = loader AND rolcanlogin
             AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
             AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
       )
       OR NOT EXISTS (
           SELECT FROM pg_roles r WHERE rolname = 'c9_app' AND NOT rolcanlogin
             AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
             AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid OR roleid = r.oid)
       )
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'app' AND nspowner = 'c9_app'::regrole)
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'c9_target' AND nspowner = 'postgres'::regrole)
       OR NOT EXISTS (SELECT FROM pg_class WHERE oid = to_regclass('c9_target.marker')
                      AND relkind = 'r' AND relowner = 'postgres'::regrole)
       OR NOT EXISTS (SELECT FROM pg_class WHERE oid = to_regclass('c9_target.etl_namespaces')
                      AND relkind = 'r' AND relowner = 'postgres'::regrole) THEN
        RAISE EXCEPTION 'app provisioning requires the dedicated local ETL target';
    END IF;
    IF ARRAY(SELECT version FROM c9_target.marker) <> ARRAY['c9-etl-local-v1'] OR
       ARRAY(SELECT m.schema_name FROM c9_target.etl_namespaces m JOIN pg_namespace n
             ON n.oid = m.schema_oid AND n.nspname = m.schema_name
             WHERE n.nspowner = 'postgres'::regrole AND m.schema_name IN ('dataset', 'grid', 'c9_etl')
             ORDER BY m.schema_name) <> ARRAY['c9_etl','dataset','grid'] THEN
        RAISE EXCEPTION 'app provisioning requires protected ETL storage';
    END IF;
    IF EXISTS (SELECT FROM pg_hba_file_rules WHERE error IS NOT NULL)
       OR NOT EXISTS (SELECT FROM pg_hba_file_rules WHERE database = ARRAY[db::text]
                      AND user_name = ARRAY['c9_runtime'] AND auth_method = 'scram-sha-256'
                      AND type = CASE WHEN db = 'c9' THEN 'host' ELSE 'local' END) THEN
        RAISE EXCEPTION 'app provisioning requires the dedicated runtime HBA rule';
    END IF;
END
$target$;
