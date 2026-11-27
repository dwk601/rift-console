REVOKE ALL ON DATABASE :"target_db" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"target_db" TO :"loader_role";
ALTER DATABASE :"target_db" ALLOW_CONNECTIONS true;
\connect :target_db

BEGIN;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
CREATE SCHEMA app AUTHORIZATION c9_app;
CREATE SCHEMA dataset AUTHORIZATION :"loader_role";
CREATE SCHEMA c9_target;
CREATE TABLE c9_target.marker (version text PRIMARY KEY);
INSERT INTO c9_target.marker VALUES ('c9-etl-local-v1');
GRANT USAGE ON SCHEMA c9_target TO :"loader_role";
GRANT SELECT ON TABLE c9_target.marker TO :"loader_role";
COMMIT;
