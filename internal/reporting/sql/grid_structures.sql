select g.lp_game_id::text, e.clock_seconds, e.structure_type, e.structure_side::text, a.team_key::text
from dataset.v_grid_games_clean g
join dataset.grid_structure_events e on e.game_id = g.game_id
left join dataset.core_team_aliases a on a.source = 'grid' and a.alias_kind = 'id'
  and a.alias = e.team_id and a.team_key in (g.blue_team_key, g.red_team_key)
where g.lp_game_id = any($1::text[])
  and e.structure_type in ('tower', 'fortifier', 'base')
order by g.lp_game_id, e.clock_seconds nulls last, e.structure_type, e.structure_side, a.team_key;
