with selected as (
    select input.game_id::dataset.game_id, input.side::dataset.side
    from unnest($1::text[], $2::text[]) as input(game_id, side)
)
select c.game_id::text, p.team_key::text, p.side::text, 'pick', p.champion_id::integer,
       p.role, c.winner_team_key = p.team_key
from selected s
join dataset.core_games c on c.game_id = s.game_id
join dataset.core_game_participants p on p.game_id = s.game_id and p.side = s.side
    and p.team_key = case s.side when 'blue' then c.blue_team_key else c.red_team_key end
union all
select c.game_id::text, (case s.side when 'blue' then c.blue_team_key else c.red_team_key end)::text,
       s.side::text, 'ban', a.champion_id::integer, null, false
from selected s
join dataset.core_games c on c.game_id = s.game_id
join dataset.lp_draft_actions d on d.game_id = s.game_id and d.side = s.side
    and d.action = 'ban' and d.is_complete
left join dataset.core_champion_aliases a on a.source = 'leaguepedia' and a.alias = d.champion;
