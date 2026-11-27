CREATE TABLE app.series (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    format smallint NOT NULL CHECK (format IN (3, 5)),
    team_a text NOT NULL CHECK (team_a <> '' AND team_a = btrim(team_a)),
    team_b text NOT NULL CHECK (team_b <> '' AND team_b = btrim(team_b)),
    revision bigint NOT NULL DEFAULT 0 CHECK (revision >= 0),
    CHECK (team_a <> team_b)
);

CREATE TABLE app.series_commands (
    series_id bigint NOT NULL REFERENCES app.series (id),
    revision bigint NOT NULL CHECK (revision > 0),
    kind text NOT NULL,
    team_key text NOT NULL,
    side text NOT NULL,
    action text NOT NULL,
    champion_id integer NOT NULL,
    PRIMARY KEY (series_id, revision),
    CHECK (CASE kind
        WHEN 'start_game' THEN team_key <> '' AND side = '' AND action = '' AND champion_id = 0
        WHEN 'record_winner' THEN team_key <> '' AND side = '' AND action = '' AND champion_id = 0
        WHEN 'apply' THEN team_key = '' AND side IN ('blue', 'red')
            AND (action = 'ban' AND champion_id >= 0 OR action = 'pick' AND champion_id > 0)
        WHEN 'undo' THEN team_key = '' AND side = '' AND action = '' AND champion_id = 0
        ELSE false
    END)
);

CREATE TABLE app.coach_plans (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    series_id bigint NOT NULL REFERENCES app.series (id)
);
CREATE INDEX coach_plans_series_id_idx ON app.coach_plans (series_id, id);

CREATE TABLE app.coach_plan_choices (
    plan_id bigint NOT NULL REFERENCES app.coach_plans (id),
    position smallint NOT NULL CHECK (position BETWEEN 1 AND 20),
    side text NOT NULL CHECK (side IN ('blue', 'red')),
    action text NOT NULL CHECK (action IN ('pick', 'ban')),
    champion_id integer NOT NULL CHECK (champion_id > 0),
    PRIMARY KEY (plan_id, position)
);

CREATE TABLE app.champion_tiers (
    team_key text NOT NULL CHECK (team_key <> '' AND team_key = btrim(team_key)),
    role text NOT NULL CHECK (role IN ('top', 'jungle', 'mid', 'bot', 'support')),
    champion_id integer NOT NULL CHECK (champion_id > 0),
    tier text NOT NULL CHECK (tier IN ('S', 'A', 'B', 'C', 'D')),
    PRIMARY KEY (team_key, role, champion_id)
);
