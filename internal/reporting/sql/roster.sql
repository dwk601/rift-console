with participants as (
    select c.game_id, c.oe_game_id, p.side, p.team_key, p.champion_id, p.role, h.handle,
           c.winner_team_key = p.team_key as won,
           count(*) over (partition by c.game_id, p.team_key, h.handle) as handle_rows
    from unnest($1::text[], $2::text[]) as input(game_id, side)
    join dataset.core_games c on c.game_id = input.game_id::dataset.game_id
    join dataset.core_game_participants p on p.game_id = c.game_id and p.side = input.side::dataset.side
        and p.team_key = case p.side when 'blue' then c.blue_team_key else c.red_team_key end
    cross join lateral (values (coalesce(nullif(btrim(p.lp_player_handle), ''),
                                         nullif(btrim(p.oe_player_handle), '')))) h(handle)
    where h.handle is not null
)
select p.game_id::text, p.team_key::text, p.role, p.handle, p.champion_id::integer, p.won,
       measured.kills, measured.deaths, measured.assists
from participants p
left join lateral (
    select min(o.kills) as kills, min(o.deaths) as deaths, min(o.assists) as assists
    from dataset.oe_games g
    join dataset.oe_game_players o on o.game_id = g.game_id and o.side = p.side
    join dataset.core_champion_aliases a on a.source = 'oracles_elixir'
        and a.alias = o.champion and a.champion_id = p.champion_id
    where g.game_id = p.oe_game_id and g.data_complete and p.handle_rows = 1
    having count(*) = 1 and count(o.kills) = 1 and count(o.deaths) = 1 and count(o.assists) = 1
) measured on true;
