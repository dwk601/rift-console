package reporting

import (
	"context"
	"time"

	"github.com/jackc/pgx/v5"
)

type Team struct {
	Key    string `json:"key"`
	Name   string `json:"name"`
	HasLCK bool   `json:"hasLck"`
}

type Stage struct {
	Key        string    `json:"key"`
	Name       string    `json:"name"`
	Season     int       `json:"season"`
	Domestic   bool      `json:"domestic"`
	LastGameAt time.Time `json:"lastGameAt"`
}

type Champion struct {
	ID   int    `json:"id"`
	Name string `json:"name"`
}

type Catalog struct {
	Teams               []Team     `json:"teams"`
	Stages              []Stage    `json:"stages"`
	Patches             []string   `json:"patches"`
	Champions           []Champion `json:"champions"`
	LatestDomesticStage string     `json:"latestDomesticStage,omitempty"`
}

const stagesSQL = `
select g.overview_page, coalesce(t.name, g.overview_page), g.year, g.is_lck, max(g.datetime_utc)
from dataset.core_games g
left join dataset.lp_tournaments t using (overview_page)
where g.overview_page is not null and g.year is not null and g.is_lck is not null
  and g.datetime_utc is not null and (not $1::boolean or g.is_lck)
group by g.overview_page, t.name, g.year, g.is_lck
order by max(g.datetime_utc) desc, g.overview_page`

func (s *Service) Catalog(ctx context.Context) (Catalog, error) {
	return readReport(ctx, s, func(tx pgx.Tx) (Catalog, error) {
		var out Catalog
		var err error
		out.Teams, err = selectRows[Team](ctx, tx, "teams", `
select team_key::text, coalesce(team_name, team_key::text), coalesce(is_lck, false)
from dataset.core_teams order by team_name, team_key`)
		if err != nil {
			return Catalog{}, err
		}
		out.Stages, err = selectRows[Stage](ctx, tx, "stages", stagesSQL, false)
		if err != nil {
			return Catalog{}, err
		}
		for _, stage := range out.Stages {
			if stage.Domestic {
				out.LatestDomesticStage = stage.Key
				break
			}
		}
		patches, err := selectRows[struct{ Patch string }](ctx, tx, "patches", `
select patch from dataset.core_patches where n_games > 0
order by patch_major desc nulls last, patch_minor desc nulls last, patch`)
		if err != nil {
			return Catalog{}, err
		}
		out.Patches = make([]string, 0, len(patches))
		for _, p := range patches {
			out.Patches = append(out.Patches, p.Patch)
		}
		out.Champions, err = selectRows[Champion](ctx, tx, "champions", `
select champion_id::integer, coalesce(name, alias, champion_id::text)
from dataset.core_champions order by name, champion_id`)
		return out, err
	})
}
