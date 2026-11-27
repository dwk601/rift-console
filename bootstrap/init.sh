#!/bin/sh
set -eu

(
    umask 077
    psql -XqAt --no-password --set=ON_ERROR_STOP=1 --username=postgres --dbname=postgres <<'SQL'
ALTER ROLE postgres PASSWORD NULL;
CREATE ROLE c9_app NOLOGIN;
\set target_db c9
\set loader_role c9_etl
SELECT replace(gen_random_uuid()::text || gen_random_uuid()::text, '-', '') AS loader_password \gset
CREATE ROLE :"loader_role" LOGIN PASSWORD :'loader_password';
CREATE DATABASE :"target_db" TEMPLATE template0 ALLOW_CONNECTIONS false;
\i /c9-bootstrap/target.sql
\i /c9-bootstrap/etl-storage.sql
\getenv data_dir PGDATA
\o :data_dir'/c9-etl.dsn'
SELECT 'postgresql://' || :'loader_role' || ':' || :'loader_password' || '@127.0.0.1:55432/' || :'target_db';
\o
SQL
)
