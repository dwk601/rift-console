select input.champion_id, coalesce(c.name, c.alias, input.champion_id::text)
from unnest($1::bigint[]) as input(champion_id)
left join dataset.core_champions c on c.champion_id = input.champion_id;
