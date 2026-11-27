DO $$
BEGIN
    IF NOT has_schema_privilege('c9_runtime', 'app', 'USAGE')
       OR NOT has_schema_privilege('c9_runtime', 'dataset', 'USAGE')
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname IN ('app', 'dataset')
                  AND has_schema_privilege('c9_runtime', oid, 'CREATE,USAGE WITH GRANT OPTION'))
       OR EXISTS (SELECT FROM pg_namespace WHERE nspname IN ('public', 'grid', 'c9_etl', 'c9_target')
                  AND has_schema_privilege('c9_runtime', oid, 'USAGE,CREATE'))
       OR EXISTS (SELECT FROM pg_namespace n CROSS JOIN LATERAL aclexplode(n.nspacl) a
                  WHERE n.nspname = 'app' AND a.grantee NOT IN ('c9_app'::regrole, 'c9_runtime'::regrole))
       OR EXISTS (SELECT FROM pg_shdepend WHERE refclassid = 'pg_authid'::regclass
                  AND refobjid = 'c9_runtime'::regrole AND deptype = 'o') THEN
        RAISE EXCEPTION 'runtime namespace or ownership boundary changed';
    END IF;

    IF EXISTS (
        WITH allowed(relname, colname, privilege) AS (
            SELECT relname, '', privilege FROM unnest(ARRAY['series', 'series_commands', 'coach_plans',
                     'coach_plan_choices', 'champion_tiers']) AS relname
            CROSS JOIN unnest(ARRAY['SELECT', 'INSERT']) AS privilege
            UNION ALL VALUES ('series', 'revision', 'UPDATE'), ('champion_tiers', 'tier', 'UPDATE')
            UNION ALL SELECT 'coach_plan_game_revisions', colname, privilege
            FROM unnest(ARRAY['plan_id', 'game_number', 'revision', 'side', 'priority_bans',
                              'first_pick_target', 'flex_picks', 'win_condition', 'status']) AS colname
            CROSS JOIN unnest(ARRAY['SELECT', 'INSERT']) AS privilege
        ), relations AS (
            SELECT oid, relname::text, relacl FROM pg_class WHERE relnamespace = 'app'::regnamespace
        ), actual AS (
            SELECT relname, '' AS colname, a.privilege_type, a.grantee, a.is_grantable
            FROM relations CROSS JOIN LATERAL aclexplode(relacl) a
            UNION ALL
            SELECT relname, attname::text, a.privilege_type, a.grantee, a.is_grantable
            FROM relations JOIN pg_attribute ON attrelid = oid
            CROSS JOIN LATERAL aclexplode(attacl) a
        )
        SELECT FROM actual
        WHERE grantee <> 'c9_app'::regrole AND NOT EXISTS (
            SELECT FROM allowed e WHERE (e.relname, e.colname, e.privilege) =
                (actual.relname, actual.colname, actual.privilege_type)
            AND actual.grantee = 'c9_runtime'::regrole AND NOT actual.is_grantable
        )
    ) THEN
        RAISE EXCEPTION 'app relation grants exceed the runtime allowlist';
    END IF;

    IF EXISTS (SELECT FROM pg_class c WHERE c.relnamespace = 'dataset'::regnamespace AND c.relkind IN ('r', 'v', 'm', 'f', 'p')
               AND (has_table_privilege('c9_runtime', c.oid,
                        'INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER,SELECT WITH GRANT OPTION')
                 OR has_any_column_privilege('c9_runtime', c.oid, 'INSERT,UPDATE,REFERENCES,SELECT WITH GRANT OPTION'))) THEN
        RAISE EXCEPTION 'dataset privileges are not read-only';
    END IF;
END
$$;
COMMIT;
