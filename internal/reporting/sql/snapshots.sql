with measured as (
    select t.*
    from unnest($1::text[], $2::text[]) as input(game_id, side)
    join dataset.core_games c on c.game_id = input.game_id::dataset.game_id
    join dataset.oe_games g on g.game_id = c.oe_game_id and g.data_complete
    join dataset.oe_game_teams t on t.game_id = g.game_id and t.side = input.side::dataset.side
        and t.team_id = case t.side when 'blue' then c.blue_team_key else c.red_team_key end
)
select m.minute, count(measured.game_id),
       avg(v.gold)::double precision, count(v.gold),
       avg(v.xp)::double precision, count(v.xp),
       avg(v.cs)::double precision, count(v.cs)
from (values (10), (15), (20), (25)) m(minute)
left join measured on true
cross join lateral (values (
    case m.minute when 10 then golddiffat10 when 15 then golddiffat15 when 20 then golddiffat20 else golddiffat25 end,
    case m.minute when 10 then xpdiffat10 when 15 then xpdiffat15 when 20 then xpdiffat20 else xpdiffat25 end,
    case m.minute when 10 then csdiffat10 when 15 then csdiffat15 when 20 then csdiffat20 else csdiffat25 end
)) v(gold, xp, cs)
group by m.minute
order by m.minute;
