with selected as (
    select c.match_id, c.n_game_in_match, c.winner_team_key,
           case input.side when 'blue' then c.blue_team_key else c.red_team_key end as team,
           case input.side when 'blue' then c.red_team_key else c.blue_team_key end as opponent
    from unnest($1::text[], $2::text[]) as input(game_id, side)
    join dataset.core_games c on c.game_id = input.game_id::dataset.game_id
    where c.match_id is not null
), played as (
    select match_id, team, opponent,
           count(*) as games, count(distinct n_game_in_match) as ordinals,
           min(n_game_in_match) as first_game, max(n_game_in_match) as last_game,
           count(*) filter (where winner_team_key = team) as won,
           count(*) filter (where winner_team_key = opponent) as lost
    from selected
    group by match_id, team, opponent
)
select p.match_id, p.team::text, p.opponent::text, m.best_of, p.won, p.lost
from played p
join dataset.lp_matches m using (match_id)
where m.is_nullified is not true
  and m.best_of > 0 and m.winner in (1, 2)
  and p.games = p.ordinals and p.first_game = 1 and p.last_game = p.games
  and p.games = p.won + p.lost and p.games = m.team1_score + m.team2_score
  and greatest(p.won, p.lost) = case m.winner when 1 then m.team1_score else m.team2_score end
  and greatest(p.won, p.lost) = m.best_of / 2 + 1
  and least(p.won, p.lost) < greatest(p.won, p.lost)
order by m.datetime_utc desc nulls last, p.match_id, p.team;
