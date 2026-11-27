package reporting

import (
	"context"

	"github.com/jackc/pgx/v5"
)

type StructureEvent struct {
	GameID          string   `json:"gameId"`
	ClockSeconds    *float64 `json:"clockSeconds"`
	Type            string   `json:"type"`
	StructureSide   *Side    `json:"structureSide"`
	CreditedTeamKey *string  `json:"creditedTeamKey"`
}

type StructureControl struct {
	Type       string    `json:"type"`
	Credit     Frequency `json:"credit"`
	Uncredited int       `json:"uncredited"`
}

type StructureReport struct {
	Coverage Coverage           `json:"coverage"`
	Events   []StructureEvent   `json:"events"`
	Control  []StructureControl `json:"control"`
}

func newStructureReport(cohortGames int) StructureReport {
	return StructureReport{
		Coverage: Coverage{CohortGames: cohortGames},
		Events:   []StructureEvent{},
		Control:  []StructureControl{{Type: "tower"}, {Type: "fortifier"}, {Type: "base"}},
	}
}

func readStructures(ctx context.Context, tx pgx.Tx, out *StructureReport, ids []string, teamKey string) error {
	events, err := selectRows[StructureEvent](ctx, tx, "GRID structures", sqlFile("grid_structures"), ids)
	if err != nil {
		return err
	}
	games := make(map[string]struct{})
	for _, event := range events {
		games[event.GameID] = struct{}{}
		for i := range out.Control {
			control := &out.Control[i]
			if event.Type != control.Type {
				continue
			}
			if event.CreditedTeamKey == nil {
				control.Uncredited++
			} else {
				control.Credit.Total++
				if *event.CreditedTeamKey == teamKey {
					control.Credit.N++
				}
			}
			break
		}
	}
	out.Events = append(out.Events, events...)
	out.Coverage.MeasuredGames = len(games)
	return nil
}
