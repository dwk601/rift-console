with matched as (
    select g.game_id, g.datetime_utc, p.side, p.team_key, p.opponent_key
    from dataset.core_games g
    cross join lateral (values
        ('blue'::text, g.blue_team_key, g.red_team_key),
        ('red'::text, g.red_team_key, g.blue_team_key)
    ) as p(side, team_key, opponent_key)
    where g.is_lck = $1::boolean
      and ($2::bigint = 0 or g.year = $2)
      and ($3::text = '' or g.overview_page = $3)
      and ($4::text = '' or g.patch = $4)
      and ($5::text = '' or p.team_key = $5)
      and ($6::text = '' or p.opponent_key = $6)
      and ($7::text = '' or p.side = $7)
      and p.team_key is not null and p.opponent_key is not null
      and g.winner_team_key in (p.team_key, p.opponent_key)
), ranked as (
    select *, dense_rank() over (order by datetime_utc desc nulls last, game_id desc) as recent
    from matched
    where not $8::boolean or datetime_utc is not null
)
select game_id::text, side, team_key::text, opponent_key::text
from ranked
where not $8::boolean or recent <= 10
order by recent, side;
