CREATE OR REPLACE FUNCTION c9_target.grant_runtime_dataset_select() RETURNS void
LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $grants$
DECLARE
    allowed record;
    columns text;
    loader name := CASE WHEN current_database() = 'c9' THEN 'c9_etl' ELSE current_database() END;
BEGIN
    IF to_regclass('c9_etl.objects') IS NULL THEN
        RETURN;
    END IF;
    FOR allowed IN
        SELECT c.oid, c.relname, a.select_columns
        FROM (VALUES
            ('core_game_participants', 'v', ARRAY[
                'game_id', 'side', 'champion_id', 'team_key', 'role', 'lp_player_handle', 'oe_player_handle'
            ]),
            ('core_games', 'v', ARRAY[
                'game_id', 'match_id', 'overview_page', 'year', 'is_lck', 'datetime_utc', 'patch',
                'n_game_in_match', 'oe_game_id', 'blue_team_key', 'red_team_key', 'winner_team_key'
            ]),
            ('core_champion_aliases', 'v', NULL), ('core_champions', 'r', NULL),
            ('core_patches', 'r', NULL), ('core_team_aliases', 'v', NULL), ('core_teams', 'r', NULL),
            ('lp_draft_actions', 'r', NULL), ('lp_matches', 'r', NULL), ('lp_tournaments', 'r', NULL),
            ('oe_game_teams', 'r', NULL), ('oe_games', 'r', NULL),
            ('oe_game_players', 'r', ARRAY['game_id', 'side', 'champion', 'kills', 'deaths', 'assists']),
            ('grid_kill_events', 'v', NULL), ('grid_objective_events', 'v', NULL), ('v_grid_games_clean', 'v', NULL),
            ('grid_structure_events', 'v', ARRAY['game_id', 'team_id', 'clock_seconds', 'structure_type', 'structure_side'])
        ) AS a(relname, kind, select_columns)
        JOIN c9_etl.objects o ON o.schema_name = 'dataset' AND o.object_name = a.relname AND o.kind = a.kind
        JOIN pg_class c ON c.oid = o.object_oid AND c.relname = a.relname AND c.relkind::text = a.kind
        JOIN pg_namespace n ON n.oid = c.relnamespace AND n.nspname = 'dataset'
        WHERE c.relowner = loader::regrole
    LOOP
        IF allowed.select_columns IS NULL THEN
            EXECUTE format('GRANT SELECT ON TABLE dataset.%I TO c9_runtime', allowed.relname);
            CONTINUE;
        END IF;

        EXECUTE format('REVOKE SELECT ON TABLE dataset.%I FROM c9_runtime RESTRICT', allowed.relname);
        SELECT string_agg(quote_ident(attname), ', ' ORDER BY attnum) INTO columns
        FROM pg_attribute WHERE attrelid = allowed.oid AND attnum > 0 AND NOT attisdropped;
        EXECUTE format('REVOKE SELECT (%s) ON TABLE dataset.%I FROM c9_runtime RESTRICT', columns, allowed.relname);
        SELECT string_agg(quote_ident(col), ', ') INTO columns FROM unnest(allowed.select_columns) AS col;
        EXECUTE format('GRANT SELECT (%s) ON TABLE dataset.%I TO c9_runtime', columns, allowed.relname);

        IF has_table_privilege('c9_runtime', allowed.oid, 'SELECT') OR EXISTS (
            SELECT FROM pg_attribute WHERE attrelid = allowed.oid AND attnum > 0 AND NOT attisdropped
            AND has_column_privilege('c9_runtime', allowed.oid, attnum, 'SELECT')
                <> (attname::text = ANY(allowed.select_columns))
        ) THEN
            RAISE EXCEPTION 'runtime SELECT privileges do not match the column allowlist on dataset.%', allowed.relname;
        END IF;
    END LOOP;
END
$grants$;
REVOKE ALL ON FUNCTION c9_target.grant_runtime_dataset_select() FROM PUBLIC;
DO $execute$
BEGIN
    EXECUTE format('GRANT EXECUTE ON FUNCTION c9_target.grant_runtime_dataset_select() TO %I',
                   CASE WHEN current_database() = 'c9' THEN 'c9_etl' ELSE current_database() END);
END
$execute$;
