package reporting

import (
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
)

type H2HReport struct {
	Team          H2HTeam      `json:"team"`
	Opponent      H2HTeam      `json:"opponent"`
	SharedComfort []SharedPick `json:"sharedComfort"`
	Sources       H2HSources   `json:"sources"`
}

type H2HSources struct {
	Picks    string `json:"picks"`
	Bans     string `json:"bans"`
	Scouting string `json:"scouting"`
	Events   string `json:"events"`
}

type H2HTeam struct {
	Cohort          Cohort        `json:"cohort"`
	RolePicks       []RolePick    `json:"rolePicks"`
	BansByTeam      BanEvidence   `json:"bansByTeam"`
	BansAgainstTeam BanEvidence   `json:"bansAgainstTeam"`
	Scouting        TeamScouting  `json:"scouting"`
	Events          EventCoverage `json:"events"`
}

type BanEvidence struct {
	Coverage Coverage      `json:"coverage"`
	Bans     []ChampionBan `json:"bans"`
}

type SharedPick struct {
	Role          Role      `json:"role"`
	ChampionID    int       `json:"championId"`
	TeamPicks     Frequency `json:"teamPicks"`
	OpponentPicks Frequency `json:"opponentPicks"`
}

type TeamScouting struct {
	Coverage  Coverage        `json:"coverage"`
	Snapshots []Snapshot      `json:"snapshots"`
	Firsts    FirstObjectives `json:"firsts"`
}

type FirstObjectives struct {
	Blood  Frequency `json:"blood"`
	Tower  Frequency `json:"tower"`
	Dragon Frequency `json:"dragon"`
	Herald Frequency `json:"herald"`
	Baron  Frequency `json:"baron"`
}

type eventStatus string

const (
	eventsAvailable   eventStatus = "available"
	eventsNoGames     eventStatus = "no_games"
	eventsOutOfScope  eventStatus = "outside_grid_coverage"
	eventsNoSource    eventStatus = "grid_unavailable"
	eventsNoCleanGame eventStatus = "no_clean_grid_games"
)

type EventCoverage struct {
	Status   eventStatus `json:"status"`
	Coverage Coverage    `json:"coverage"`
}

// H2H compares two independent team samples, not just games between the teams.
func (s *Service) H2H(ctx context.Context, f Filters) (H2HReport, error) {
	if err := f.validate(); err != nil {
		return H2HReport{}, err
	}
	if f.TeamKey == "" || f.OpponentKey == "" || f.Competition == International || f.Stage != "" || f.Patch != "" || f.Side != "" ||
		!(f.Season == 2025 && !f.Last10 || f.Season == 2026 && f.Last10) {
		return H2HReport{}, fmt.Errorf("%w: h2h requires two teams and either LCK 2025 or LCK 2026 last ten", ErrInvalidFilter)
	}
	return readReport(ctx, s, func(tx pgx.Tx) (H2HReport, error) {
		teamFilter := f
		teamFilter.OpponentKey = ""
		team, teamGames, err := selectCohort(ctx, tx, teamFilter)
		if err != nil {
			return H2HReport{}, err
		}
		opponentFilter := teamFilter
		opponentFilter.TeamKey = f.OpponentKey
		opponent, opponentGames, err := selectCohort(ctx, tx, opponentFilter)
		if err != nil {
			return H2HReport{}, err
		}

		draft, err := readH2HDraft(ctx, tx, teamGames, opponentGames)
		if err != nil {
			return H2HReport{}, err
		}
		var gridAvailable bool
		if f.Season == 2025 && team.Games+opponent.Games > 0 {
			gridAvailable, err = cleanGridAvailable(ctx, tx)
			if err != nil {
				return H2HReport{}, err
			}
		}
		a, err := readH2HTeam(ctx, tx, team, teamGames, draft, gridAvailable)
		if err != nil {
			return H2HReport{}, err
		}
		b, err := readH2HTeam(ctx, tx, opponent, opponentGames, draft, gridAvailable)
		if err != nil {
			return H2HReport{}, err
		}
		return H2HReport{
			Team: a, Opponent: b, SharedComfort: sharedComfort(a.RolePicks, b.RolePicks),
			Sources: H2HSources{Picks: "Leaguepedia", Bans: "Leaguepedia", Scouting: "Oracle's Elixir", Events: "Clean GRID"},
		}, nil
	})
}

type gameSide struct {
	id   string
	side Side
}

func (g game) otherSide() game {
	side := Blue
	if g.Side == Blue {
		side = Red
	}
	return game{g.ID, side, g.OpponentKey, g.TeamKey}
}

func readH2HDraft(ctx context.Context, tx pgx.Tx, team, opponent []game) (map[gameSide][]draftFact, error) {
	seen := make(map[gameSide]bool)
	var selected []game
	for _, games := range [2][]game{team, opponent} {
		for _, g := range games {
			for _, perspective := range [2]game{g, g.otherSide()} {
				key := gameSide{perspective.ID, perspective.Side}
				if !seen[key] {
					selected = append(selected, perspective)
					seen[key] = true
				}
			}
		}
	}
	facts, err := readDraft(ctx, tx, selected)
	if err != nil {
		return nil, err
	}
	bySide := make(map[gameSide][]draftFact, len(selected))
	for _, fact := range facts {
		key := gameSide{fact.GameID, fact.Side}
		bySide[key] = append(bySide[key], fact)
	}
	return bySide, nil
}

func readH2HTeam(ctx context.Context, tx pgx.Tx, cohort Cohort, games []game, draft map[gameSide][]draftFact, gridAvailable bool) (H2HTeam, error) {
	var own, opposingBans []draftFact
	for _, g := range games {
		own = append(own, draft[gameSide{g.ID, g.Side}]...)
		for _, f := range draft[gameSide{g.ID, g.otherSide().Side}] {
			if f.Action == Ban {
				opposingBans = append(opposingBans, f)
			}
		}
	}
	by, against := summarizeDraft(own), summarizeDraft(opposingBans)
	byReport := by.report()
	out := H2HTeam{
		Cohort: cohort, RolePicks: byReport.RolePicks,
		BansByTeam:      BanEvidence{Coverage{MeasuredGames: by.banGames, CohortGames: cohort.Games}, byReport.Bans},
		BansAgainstTeam: BanEvidence{Coverage{MeasuredGames: against.banGames, CohortGames: cohort.Games}, against.report().Bans},
		Scouting:        TeamScouting{Coverage: Coverage{CohortGames: cohort.Games}, Snapshots: []Snapshot{}},
		Events:          EventCoverage{Coverage: Coverage{CohortGames: cohort.Games}},
	}
	if len(games) == 0 {
		out.Events.Status = eventsNoGames
		return out, nil
	}
	ids, sides := gameArgs(games)
	var err error
	out.Scouting.Snapshots, out.Scouting.Coverage.MeasuredGames, err = readSnapshots(ctx, tx, ids, sides)
	if err != nil {
		return H2HTeam{}, err
	}
	out.Scouting.Firsts, err = readFirstObjectives(ctx, tx, ids, sides)
	if err != nil {
		return H2HTeam{}, err
	}
	switch {
	case cohort.Filters.Season != 2025:
		out.Events.Status = eventsOutOfScope
	case !gridAvailable:
		out.Events.Status = eventsNoSource
	default:
		out.Events.Coverage.MeasuredGames, err = countCleanGridGames(ctx, tx, ids)
		out.Events.Status = eventsNoCleanGame
		if out.Events.Coverage.MeasuredGames > 0 {
			out.Events.Status = eventsAvailable
		}
	}
	return out, err
}

func readFirstObjectives(ctx context.Context, tx pgx.Tx, ids, sides []string) (FirstObjectives, error) {
	rows, err := selectRows[struct{ Blood, Tower, Dragon, Herald, Baron *bool }](
		ctx, tx, "OE first objectives", sqlFile("first_objectives"), ids, sides)
	var out FirstObjectives
	for _, row := range rows {
		countFlag(&out.Blood, row.Blood)
		countFlag(&out.Tower, row.Tower)
		countFlag(&out.Dragon, row.Dragon)
		countFlag(&out.Herald, row.Herald)
		countFlag(&out.Baron, row.Baron)
	}
	return out, err
}

func countFlag(frequency *Frequency, measured *bool) {
	if measured != nil {
		frequency.Total++
		if *measured {
			frequency.N++
		}
	}
}

func sharedComfort(team, opponent []RolePick) []SharedPick {
	other := make(map[roleChampion]Frequency, len(opponent))
	for _, pick := range opponent {
		other[roleChampion{pick.Role, pick.ChampionID}] = pick.Picks
	}
	out := []SharedPick{}
	for _, pick := range team {
		if opponentPicks, ok := other[roleChampion{pick.Role, pick.ChampionID}]; ok {
			out = append(out, SharedPick{pick.Role, pick.ChampionID, pick.Picks, opponentPicks})
		}
	}
	return out
}
