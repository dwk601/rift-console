select g.lp_game_id::text, a.team_key::text, e.category, e.objective_type,
       e.clock_seconds, e.x, e.y
from dataset.v_grid_games_clean g
join dataset.grid_objective_events e on e.game_id = g.game_id
join dataset.core_team_aliases a on a.source = 'grid' and a.alias_kind = 'id' and a.alias = e.team_id
where g.lp_game_id = any($1::text[])
  and a.team_key in (g.blue_team_key, g.red_team_key)
  and e.category in ('slay', 'plate') and e.objective_type is not null
order by g.lp_game_id, e.clock_seconds nulls last, e.sequence_number, e.event_id;
