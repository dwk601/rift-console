DO $server$
BEGIN
    IF current_database() <> 'c9' OR session_user <> 'postgres' OR current_user <> 'postgres'
       OR inet_server_addr() IS NOT NULL OR current_setting('port') <> '5432'
       OR current_setting('server_version_num')::int / 10000 <> 16
       OR current_setting('data_directory') <> '/var/lib/postgresql/data'
       OR NOT EXISTS (SELECT FROM pg_database WHERE datname = 'c9' AND datdba = 'postgres'::regrole) THEN
        RAISE EXCEPTION 'not the expected private PostgreSQL 16 server';
    END IF;
END
$server$;
