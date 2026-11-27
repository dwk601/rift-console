DO $check$
BEGIN
    IF EXISTS (
        SELECT FROM (VALUES ('series'), ('series_commands'), ('coach_plans'), ('coach_plan_choices'),
                            ('champion_tiers'), ('schema_migrations'), ('coach_plan_game_revisions')) AS a(relname)
        LEFT JOIN pg_class c ON c.relnamespace = 'app'::regnamespace AND c.relname = a.relname
        WHERE c.oid IS NULL OR c.relowner <> 'c9_app'::regrole OR c.relkind <> 'r'
    ) THEN
        RAISE EXCEPTION 'app migrations must own the coach tables and ledger';
    END IF;
END
$check$;
GRANT USAGE ON SCHEMA app, dataset TO c9_runtime;
GRANT SELECT, INSERT ON app.series, app.series_commands, app.coach_plans, app.coach_plan_choices,
                        app.champion_tiers TO c9_runtime;
GRANT UPDATE (revision) ON app.series TO c9_runtime;
GRANT UPDATE (tier) ON app.champion_tiers TO c9_runtime;
GRANT SELECT (plan_id, game_number, revision, side, priority_bans, first_pick_target, flex_picks, win_condition, status),
      INSERT (plan_id, game_number, revision, side, priority_bans, first_pick_target, flex_picks, win_condition, status)
ON app.coach_plan_game_revisions TO c9_runtime;
SELECT c9_target.grant_runtime_dataset_select();
