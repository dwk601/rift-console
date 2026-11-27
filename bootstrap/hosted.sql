-- Input variables (set by the host bootstrap command): loader_verifier, profile metadata and roots.
BEGIN;
SET LOCAL search_path TO pg_catalog, pg_temp;
SET LOCAL lock_timeout TO '5s';
SET LOCAL log_statement TO 'none';
SET LOCAL log_min_error_statement TO 'panic';
SET LOCAL log_duration TO off;
SET LOCAL log_min_duration_statement TO -1;
SET LOCAL log_min_duration_sample TO -1;
SET LOCAL log_transaction_sample_rate TO 0;
SELECT pg_advisory_xact_lock(2111789514, 351902) \gset lock_

SELECT to_regnamespace('c9_target') IS NOT NULL AS has_marker_namespace \gset
\if :has_marker_namespace
ROLLBACK;
SELECT 'existing';
\else
DO $fresh$
BEGIN
    IF pg_stat_file('c9-private-etl.password', true) IS NOT NULL
       OR EXISTS (SELECT FROM pg_roles WHERE rolname IN ('c9_etl', 'c9_app', 'c9_runtime'))
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname NOT IN ('public', 'information_schema')
                  AND nspname !~ '^pg_(catalog|toast|temp_[0-9]+|toast_temp_[0-9]+)$')
       OR EXISTS (SELECT FROM pg_depend WHERE refclassid = 'pg_namespace'::regclass
                  AND refobjid = 'public'::regnamespace)
       OR EXISTS (SELECT FROM pg_extension WHERE extname <> 'plpgsql') THEN
        RAISE EXCEPTION 'bootstrap will not adopt existing roles or database objects';
    END IF;
END
$fresh$;

CREATE ROLE c9_etl LOGIN NOINHERIT NOSUPERUSER NOCREATEROLE NOCREATEDB NOREPLICATION NOBYPASSRLS
    PASSWORD :'loader_verifier';
\unset loader_verifier
REVOKE ALL ON DATABASE c9 FROM PUBLIC;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT CONNECT ON DATABASE c9 TO c9_etl;

CREATE SCHEMA c9_target AUTHORIZATION postgres;
CREATE TABLE c9_target.marker (
    version text PRIMARY KEY CHECK (version = 'c9-etl-private-v1'),
    profile text NOT NULL CHECK (profile IN ('hosted', 'disposable')),
    resource text NOT NULL,
    destination text NOT NULL,
    container_name text NOT NULL,
    network_name text NOT NULL,
    volume_name text NOT NULL,
    mount_path text NOT NULL,
    c9_data_dir text NOT NULL,
    stl_data_dir text NOT NULL,
    system_identifier bigint NOT NULL,
    database_oid oid NOT NULL,
    loader_oid oid NOT NULL
);
INSERT INTO c9_target.marker
SELECT 'c9-etl-private-v1', :'profile', :'resource', :'destination', :'container_name', :'network_name',
       :'volume_name', :'mount_path', :'c9_data_dir', :'stl_data_dir', system_identifier,
       (SELECT oid FROM pg_database WHERE datname = current_database()), 'c9_etl'::regrole::oid
FROM pg_control_system();

CREATE FUNCTION c9_target.identity_matches() RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp
RETURN coalesce((SELECT m.system_identifier = s.system_identifier AND m.database_oid = d.oid
                        AND m.loader_oid = r.oid
                 FROM c9_target.marker AS m CROSS JOIN pg_control_system() AS s
                 JOIN pg_database AS d ON d.datname = current_database()
                 JOIN pg_roles AS r ON r.rolname = 'c9_etl'), false);
REVOKE ALL ON FUNCTION c9_target.identity_matches() FROM PUBLIC;

CREATE SCHEMA dataset AUTHORIZATION postgres;
CREATE SCHEMA grid AUTHORIZATION postgres;
CREATE SCHEMA c9_etl AUTHORIZATION postgres;
CREATE TABLE c9_target.etl_namespaces (schema_name text PRIMARY KEY, schema_oid oid NOT NULL);
INSERT INTO c9_target.etl_namespaces
SELECT nspname, oid FROM pg_namespace WHERE nspname IN ('c9_etl', 'dataset', 'grid');

GRANT USAGE ON SCHEMA c9_target TO c9_etl;
GRANT SELECT ON c9_target.marker, c9_target.etl_namespaces TO c9_etl;
GRANT EXECUTE ON FUNCTION c9_target.identity_matches() TO c9_etl;
GRANT USAGE, CREATE ON SCHEMA c9_etl, dataset, grid TO c9_etl;
COMMIT;
SELECT 'created';
\endif
