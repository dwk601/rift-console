create domain dataset.team_key as text;
create domain dataset.game_id as text;
create domain dataset.champion_id as integer;
create type dataset.side as enum ('blue', 'red');

insert into c9_etl.objects values
    ('dataset', 'team_key', 'd', 'dataset.team_key'::regtype::oid),
    ('dataset', 'game_id', 'd', 'dataset.game_id'::regtype::oid),
    ('dataset', 'champion_id', 'd', 'dataset.champion_id'::regtype::oid),
    ('dataset', 'side', 'e', 'dataset.side'::regtype::oid);
