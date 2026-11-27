CREATE TABLE app.coach_plan_game_revisions (
    plan_id bigint NOT NULL REFERENCES app.coach_plans (id),
    game_number smallint NOT NULL CHECK (game_number BETWEEN 1 AND 5),
    revision bigint NOT NULL CHECK (revision > 0),
    side text NOT NULL CHECK (side IN ('blue', 'red')),
    priority_bans integer[] NOT NULL CHECK (cardinality(priority_bans) <= 5
        AND coalesce(array_ndims(priority_bans), 1) = 1 AND (0 < ALL (priority_bans)) IS TRUE),
    first_pick_target integer CHECK (first_pick_target > 0),
    flex_picks integer[] NOT NULL CHECK (cardinality(flex_picks) <= 5
        AND coalesce(array_ndims(flex_picks), 1) = 1 AND (0 < ALL (flex_picks)) IS TRUE),
    win_condition text NOT NULL CHECK (char_length(win_condition) <= 500),
    status text NOT NULL CHECK (status IN ('draft', 'ready')),
    PRIMARY KEY (plan_id, game_number, revision)
);
