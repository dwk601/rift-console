select t.firstblood, t.firsttower, t.firstdragon, t.firstherald, t.firstbaron
from unnest($1::text[], $2::text[]) as input(game_id, side)
join dataset.core_games c on c.game_id = input.game_id::dataset.game_id
join dataset.oe_games g on g.game_id = c.oe_game_id and g.data_complete
join dataset.oe_game_teams t on t.game_id = g.game_id and t.side = input.side::dataset.side
    and t.team_id = case t.side when 'blue' then c.blue_team_key else c.red_team_key end;
