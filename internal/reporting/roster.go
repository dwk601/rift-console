package reporting

import (
	"cmp"
	"context"
	"slices"

	"github.com/jackc/pgx/v5"
)

type RoleRoster struct {
	TeamKey string `json:"teamKey"`
	Role    Role   `json:"role"`
	Handle  string `json:"handle"`
	Games   int    `json:"games"`
}

type PlayerKDA struct {
	Kills   int      `json:"kills"`
	Deaths  int      `json:"deaths"`
	Assists int      `json:"assists"`
	Ratio   *float64 `json:"ratio"`
}

type PlayedChampion struct {
	ChampionID int       `json:"championId"`
	Wins       Frequency `json:"wins"`
}

type PlayerRoster struct {
	TeamKey       string           `json:"teamKey"`
	Handle        string           `json:"handle"`
	Games         int              `json:"games"`
	MeasuredGames int              `json:"measuredGames"`
	KDA           *PlayerKDA       `json:"kda"`
	Champions     []PlayedChampion `json:"champions"`
}

type RosterReport struct {
	Cohort  Cohort         `json:"cohort"`
	Roles   []RoleRoster   `json:"roles"`
	Players []PlayerRoster `json:"players"`
}

type rosterFact struct {
	GameID, TeamKey        string
	SourceRole             *string
	Handle                 string
	ChampionID             int
	Won                    bool
	Kills, Deaths, Assists *int
}

type rosterPlayer struct{ team, handle string }

type playerEvidence struct {
	games     map[string]struct{}
	measured  int
	kda       PlayerKDA
	champions map[int]Frequency
}

func (s *Service) Rosters(ctx context.Context, f Filters) (RosterReport, error) {
	if err := f.validate(); err != nil {
		return RosterReport{}, err
	}
	return readReport(ctx, s, func(tx pgx.Tx) (RosterReport, error) {
		cohort, games, err := selectCohort(ctx, tx, f)
		if err != nil {
			return RosterReport{}, err
		}
		var facts []rosterFact
		if len(games) > 0 {
			ids, sides := gameArgs(games)
			facts, err = selectRows[rosterFact](ctx, tx, "roster evidence", sqlFile("roster"), ids, sides)
			if err != nil {
				return RosterReport{}, err
			}
		}
		return summarizeRoster(cohort, facts), nil
	})
}

func summarizeRoster(cohort Cohort, facts []rosterFact) RosterReport {
	appearances := make(map[RoleRoster]map[string]struct{})
	players := make(map[rosterPlayer]*playerEvidence)
	for _, fact := range facts {
		if role := parseRole(fact.SourceRole); role != "" {
			key := RoleRoster{TeamKey: fact.TeamKey, Role: role, Handle: fact.Handle}
			recordGame(appearances, key, fact.GameID)
		}
		key := rosterPlayer{fact.TeamKey, fact.Handle}
		if players[key] == nil {
			players[key] = &playerEvidence{games: make(map[string]struct{}), champions: make(map[int]Frequency)}
		}
		players[key].record(fact)
	}
	out := RosterReport{Cohort: cohort, Roles: make([]RoleRoster, 0, len(appearances)), Players: make([]PlayerRoster, 0, len(players))}
	for entry, observed := range appearances {
		entry.Games = len(observed)
		out.Roles = append(out.Roles, entry)
	}
	slices.SortFunc(out.Roles, func(a, b RoleRoster) int {
		return cmp.Or(cmp.Compare(a.TeamKey, b.TeamKey), cmp.Compare(a.Role, b.Role),
			cmp.Compare(b.Games, a.Games), cmp.Compare(a.Handle, b.Handle))
	})
	for key, evidence := range players {
		out.Players = append(out.Players, evidence.report(key))
	}
	slices.SortFunc(out.Players, func(a, b PlayerRoster) int {
		return cmp.Or(cmp.Compare(a.TeamKey, b.TeamKey), cmp.Compare(a.Handle, b.Handle))
	})
	return out
}

func (e *playerEvidence) record(f rosterFact) {
	e.games[f.GameID] = struct{}{}
	if f.Kills == nil || f.Deaths == nil || f.Assists == nil {
		return
	}
	e.measured++
	e.kda.Kills += *f.Kills
	e.kda.Deaths += *f.Deaths
	e.kda.Assists += *f.Assists
	wins := e.champions[f.ChampionID]
	wins.Total++
	if f.Won {
		wins.N++
	}
	e.champions[f.ChampionID] = wins
}

func (e *playerEvidence) report(key rosterPlayer) PlayerRoster {
	out := PlayerRoster{TeamKey: key.team, Handle: key.handle, Games: len(e.games), MeasuredGames: e.measured,
		Champions: make([]PlayedChampion, 0, len(e.champions))}
	if e.measured > 0 {
		out.KDA = &e.kda
		if e.kda.Deaths > 0 {
			ratio := float64(e.kda.Kills+e.kda.Assists) / float64(e.kda.Deaths)
			out.KDA.Ratio = &ratio
		}
	}
	for id, wins := range e.champions {
		out.Champions = append(out.Champions, PlayedChampion{ChampionID: id, Wins: wins})
	}
	slices.SortFunc(out.Champions, func(a, b PlayedChampion) int {
		return cmp.Or(cmp.Compare(b.Wins.Total, a.Wins.Total), cmp.Compare(a.ChampionID, b.ChampionID))
	})
	return out
}
