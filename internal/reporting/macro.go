package reporting

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
)

type Coverage struct {
	MeasuredGames int `json:"measuredGames"`
	CohortGames   int `json:"cohortGames"`
}

type Mean struct {
	Value *float64 `json:"value"`
	N     int      `json:"n"`
}

type Snapshot struct {
	Minute int  `json:"minute"`
	Gold   Mean `json:"goldDiff"`
	XP     Mean `json:"xpDiff"`
	CS     Mean `json:"csDiff"`
}

type Position struct {
	X float64 `json:"x"`
	Y float64 `json:"y"`
}

type Kill struct {
	GameID        string    `json:"gameId"`
	ClockSeconds  *float64  `json:"clockSeconds"`
	KillerTeamKey *string   `json:"killerTeamKey"`
	VictimTeamKey *string   `json:"victimTeamKey"`
	Killer        *Position `json:"killer"`
	Victim        *Position `json:"victim"`
}

type Objective struct {
	GameID       string    `json:"gameId"`
	TeamKey      string    `json:"teamKey"`
	Category     string    `json:"category"`
	Type         string    `json:"type"`
	ClockSeconds *float64  `json:"clockSeconds"`
	Position     *Position `json:"position"`
}

type MacroReport struct {
	Cohort     Cohort          `json:"cohort"`
	GRID       Coverage        `json:"gridCoverage"`
	OE         Coverage        `json:"oeCoverage"`
	Snapshots  []Snapshot      `json:"snapshots"`
	Kills      []Kill          `json:"kills"`
	Objectives []Objective     `json:"objectives"`
	Structures StructureReport `json:"structures"`
}

func (s *Service) Macro(ctx context.Context, f Filters) (MacroReport, error) {
	if err := f.validate(); err != nil {
		return MacroReport{}, err
	}
	if f.TeamKey == "" {
		return MacroReport{}, fmt.Errorf("%w: macro requires a team", ErrInvalidFilter)
	}
	return readReport(ctx, s, func(tx pgx.Tx) (MacroReport, error) {
		cohort, games, err := selectCohort(ctx, tx, f)
		if err != nil {
			return MacroReport{}, err
		}
		out := MacroReport{Cohort: cohort, GRID: Coverage{CohortGames: cohort.Games}, OE: Coverage{CohortGames: cohort.Games}}
		out.Kills, out.Objectives = []Kill{}, []Objective{}
		out.Structures = newStructureReport(cohort.Games)
		ids, sides := gameArgs(games)
		out.Snapshots, out.OE.MeasuredGames, err = readSnapshots(ctx, tx, ids, sides)
		if err != nil {
			return MacroReport{}, err
		}
		if len(ids) != 0 {
			if err := readEvents(ctx, tx, &out, ids, f.TeamKey); err != nil {
				return MacroReport{}, err
			}
		}
		return out, nil
	})
}

func readSnapshots(ctx context.Context, tx pgx.Tx, ids, sides []string) ([]Snapshot, int, error) {
	type row struct {
		Minute, Games int
		Gold          *float64
		GoldN         int
		XP            *float64
		XPN           int
		CS            *float64
		CSN           int
	}
	rows, err := selectRows[row](ctx, tx, "OE snapshots", sqlFile("snapshots"), ids, sides)
	if err != nil {
		return nil, 0, err
	}
	snapshots := make([]Snapshot, 0, len(rows))
	var measuredGames int
	for _, r := range rows {
		measuredGames = r.Games
		snapshots = append(snapshots, Snapshot{r.Minute, Mean{r.Gold, r.GoldN}, Mean{r.XP, r.XPN}, Mean{r.CS, r.CSN}})
	}
	return snapshots, measuredGames, nil
}

func cleanGridAvailable(ctx context.Context, tx pgx.Tx) (bool, error) {
	status, err := selectRows[struct{ Present bool }](ctx, tx, "GRID availability", `
select pg_catalog.to_regclass('dataset.v_grid_games_clean') is not null`)
	if err != nil {
		return false, err
	}
	return status[0].Present, nil
}

func countCleanGridGames(ctx context.Context, tx pgx.Tx, ids []string) (int, error) {
	counts, err := selectRows[struct{ Games int }](ctx, tx, "GRID coverage", `
select count(distinct lp_game_id) from dataset.v_grid_games_clean where lp_game_id = any($1::text[])`, ids)
	if err != nil {
		return 0, err
	}
	return counts[0].Games, nil
}

func readEvents(ctx context.Context, tx pgx.Tx, out *MacroReport, ids []string, teamKey string) error {
	available, err := cleanGridAvailable(ctx, tx)
	if err != nil || !available {
		return err
	}
	out.GRID.MeasuredGames, err = countCleanGridGames(ctx, tx, ids)
	if err != nil || out.GRID.MeasuredGames == 0 {
		return err
	}
	type killRow struct {
		GameID                             string
		Clock                              *float64
		KillerTeam, VictimTeam             *string
		KillerX, KillerY, VictimX, VictimY *float64
	}
	kills, err := selectRows[killRow](ctx, tx, "GRID kills", sqlFile("grid_kills"), ids, teamKey)
	if err != nil {
		return err
	}
	for _, r := range kills {
		out.Kills = append(out.Kills, Kill{r.GameID, r.Clock, r.KillerTeam, r.VictimTeam,
			measuredPosition(r.KillerX, r.KillerY), measuredPosition(r.VictimX, r.VictimY)})
	}
	type objectiveRow struct {
		GameID, TeamKey, Category, Type string
		Clock, X, Y                     *float64
	}
	objectives, err := selectRows[objectiveRow](ctx, tx, "GRID objectives", sqlFile("grid_objectives"), ids)
	if err != nil {
		return err
	}
	for _, r := range objectives {
		out.Objectives = append(out.Objectives, Objective{r.GameID, r.TeamKey, r.Category, r.Type, r.Clock, measuredPosition(r.X, r.Y)})
	}
	return readStructures(ctx, tx, &out.Structures, ids, teamKey)
}

func measuredPosition(x, y *float64) *Position {
	if x == nil || y == nil {
		return nil
	}
	return &Position{X: *x, Y: *y}
}
