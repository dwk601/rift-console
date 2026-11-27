BEGIN;
SET LOCAL search_path TO pg_catalog, pg_temp;
SET LOCAL lock_timeout TO '5s';
SET LOCAL statement_timeout TO '20s';
SET LOCAL log_statement TO 'none';
SET LOCAL log_min_error_statement TO 'panic';
SET LOCAL log_duration TO off;
SET LOCAL log_min_duration_statement TO -1;
SET LOCAL log_min_duration_sample TO -1;
SET LOCAL log_transaction_sample_rate TO 0;
SELECT pg_advisory_xact_lock(hashtext('c9data.etl.prepare_reload'), 1) \gset lock_

SELECT count(*) = 1 AND coalesce(bool_and(c9_target.identity_matches() AND
       jsonb_build_array(version, profile, resource, destination, container_name, network_name,
                         volume_name, mount_path, c9_data_dir, stl_data_dir)
           = convert_from(decode(:'target_hex', 'hex'), 'UTF8')::jsonb), false) AS target_ok
FROM c9_target.marker \gset
\if :target_ok
\else
DO $$ BEGIN RAISE EXCEPTION 'private database target changed'; END $$;
\endif

SELECT to_regclass('c9_target.app_runtime') IS NULL AS fresh \gset
\if :fresh
DO $$
BEGIN
    IF EXISTS (SELECT FROM pg_roles WHERE rolname IN ('c9_app', 'c9_runtime'))
       OR to_regnamespace('app') IS NOT NULL
       OR to_regprocedure('c9_target.grant_runtime_dataset_select()') IS NOT NULL THEN
        RAISE EXCEPTION 'will not adopt unmarked app roles or objects';
    END IF;
END
$$;
CREATE ROLE c9_app NOLOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS;
CREATE ROLE c9_runtime LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS
    PASSWORD :'runtime_verifier';
CREATE SCHEMA app AUTHORIZATION c9_app;
CREATE TABLE c9_target.app_runtime (
    role_oid oid PRIMARY KEY,
    owner_oid oid NOT NULL,
    schema_oid oid NOT NULL
);
INSERT INTO c9_target.app_runtime VALUES ('c9_runtime'::regrole, 'c9_app'::regrole, 'app'::regnamespace);
GRANT CONNECT ON DATABASE c9 TO c9_runtime;
\else
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM pg_class c WHERE c.oid = 'c9_target.app_runtime'::regclass
                   AND c.relkind = 'r' AND c.relowner = 'postgres'::regrole AND NOT c.relrowsecurity
                   AND NOT EXISTS (SELECT FROM aclexplode(c.relacl) WHERE grantee <> c.relowner)
                   AND NOT EXISTS (SELECT FROM pg_attribute WHERE attrelid = c.oid AND attacl IS NOT NULL))
       OR (SELECT count(*) FROM c9_target.app_runtime) <> 1
       OR NOT EXISTS (SELECT FROM c9_target.app_runtime
                      WHERE role_oid = to_regrole('c9_runtime') AND owner_oid = to_regrole('c9_app')
                        AND schema_oid = to_regnamespace('app'))
       OR NOT EXISTS (SELECT FROM pg_class WHERE oid = to_regclass('app.schema_migrations')
                      AND relkind = 'r' AND relowner = to_regrole('c9_app') AND NOT relrowsecurity) THEN
        RAISE EXCEPTION 'protected app identity or migration ledger changed';
    END IF;
END
$$;
\endif

SELECT coalesce((SELECT rolpassword = :'runtime_verifier' FROM pg_authid WHERE rolname = 'c9_runtime'), false)
    AS credential_ok \gset
\unset runtime_verifier
\if :credential_ok
\else
DO $$ BEGIN RAISE EXCEPTION 'runtime credential does not match the provisioned SCRAM login'; END $$;
\endif

DO $$
BEGIN
    IF (SELECT count(*) FROM pg_authid AS r WHERE rolname IN ('c9_app', 'c9_runtime')
        AND rolcanlogin = (rolname = 'c9_runtime')
        AND (rolname = 'c9_runtime' OR rolpassword IS NULL)
        AND NOT (rolinherit OR rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
        AND (rolvaliduntil IS NULL OR rolvaliduntil = 'infinity'::timestamptz)
        AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid OR roleid = r.oid)
        AND NOT EXISTS (SELECT FROM pg_db_role_setting WHERE setrole = r.oid)) <> 2
       OR NOT EXISTS (SELECT FROM pg_namespace WHERE nspname = 'app' AND nspowner = 'c9_app'::regrole)
       OR NOT has_database_privilege('c9_runtime', 'c9', 'CONNECT')
       OR has_database_privilege('c9_runtime', 'c9', 'CREATE,TEMPORARY,CONNECT WITH GRANT OPTION') THEN
        RAISE EXCEPTION 'app owner or runtime login is not restricted';
    END IF;
END
$$;
