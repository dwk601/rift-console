select g.lp_game_id::text, e.clock_seconds,
       killer.team_key::text, victim.team_key::text,
       e.killer_x, e.killer_y, e.victim_x, e.victim_y
from dataset.v_grid_games_clean g
join dataset.grid_kill_events e on e.game_id = g.game_id
left join dataset.core_team_aliases killer on killer.source = 'grid' and killer.alias_kind = 'id'
    and killer.alias = e.killer_team_id
left join dataset.core_team_aliases victim on victim.source = 'grid' and victim.alias_kind = 'id'
    and victim.alias = e.victim_team_id
where g.lp_game_id = any($1::text[])
  and $2::text in (killer.team_key, victim.team_key)
  and ((e.killer_x is not null and e.killer_y is not null)
    or (e.victim_x is not null and e.victim_y is not null))
order by g.lp_game_id, e.clock_seconds nulls last, e.sequence_number, e.event_id;
