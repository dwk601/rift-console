select g.game_id::text, p.side::text, p.champion_id::integer, p.role,
       case when g.blue_team_key <> g.red_team_key
              and g.winner_team_key in (g.blue_team_key, g.red_team_key)
            then g.winner_team_key = p.team_key end as won
from unnest($1::text[]) as input(game_id)
join dataset.core_games g on g.game_id = input.game_id::dataset.game_id
join dataset.core_game_participants p on p.game_id = g.game_id
    and p.team_key = case p.side when 'blue' then g.blue_team_key when 'red' then g.red_team_key end;
