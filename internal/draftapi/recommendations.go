package draftapi

import (
	"net/http"
	"net/url"
	"strconv"
	"strings"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/reporting"
)

type evidenceQuery struct {
	revision draft.Revision
	filters  reporting.Filters
	role     reporting.Role
	side     string
	boardID  appstore.SeriesID
	assigned map[draft.ChampionID]reporting.Role
}

func parseEvidenceQuery(raw string, allowRole bool) (evidenceQuery, error) {
	var q evidenceQuery
	values, err := url.ParseQuery(raw)
	if err != nil || !values.Has("revision") {
		return q, invalidRequest
	}
	for key, parts := range values {
		if len(parts) != 1 || parts[0] == "" {
			return q, invalidRequest
		}
		v := parts[0]
		switch key {
		case "revision":
			var rev uint64
			rev, err = strconv.ParseUint(v, 10, 64)
			q.revision = draft.Revision(rev)
		case "boardId":
			var id int64
			id, err = strconv.ParseInt(v, 10, 64)
			if id <= 0 {
				return q, invalidRequest
			}
			q.boardID = appstore.SeriesID(id)
		case "assign":
			q.assigned, err = parseAssignments(v)
		case "role":
			if !allowRole {
				return q, invalidRequest
			}
			if v != "all" {
				if !appstore.Role(v).Valid() {
					return q, invalidRequest
				}
				q.role = reporting.Role(v)
			}
		case "side":
			if v != "all" && v != "blue" && v != "red" {
				return q, invalidRequest
			}
			q.side = v
		case "competition":
			q.filters.Competition = reporting.Competition(v)
		case "season":
			q.filters.Season, err = strconv.Atoi(v)
			if q.filters.Season <= 0 {
				return q, invalidRequest
			}
		case "stage":
			q.filters.Stage = v
		case "patch":
			q.filters.Patch = v
		case "last10":
			q.filters.Last10, err = strconv.ParseBool(v)
		default:
			return q, invalidRequest
		}
		if err != nil {
			return q, invalidRequest
		}
	}
	if (q.boardID != 0) != (len(q.assigned) != 0) {
		return q, invalidRequest
	}
	return q, nil
}

func parseAssignments(raw string) (map[draft.ChampionID]reporting.Role, error) {
	assigned := make(map[draft.ChampionID]reporting.Role)
	for _, pair := range strings.SplitN(raw, ",", 11) {
		key, role, ok := strings.Cut(pair, ":")
		id, err := strconv.ParseInt(key, 10, 32)
		champ := draft.ChampionID(id)
		if !ok || err != nil || id <= 0 || !appstore.Role(role).Valid() || assigned[champ] != "" || len(assigned) == 10 {
			return nil, invalidRequest
		}
		assigned[champ] = reporting.Role(role)
	}
	return assigned, nil
}

func lockedPicks(game draft.Game, assigned map[draft.ChampionID]reporting.Role) (map[draft.Side][]reporting.LockedPick, error) {
	roles := make(map[draft.Side]map[reporting.Role]bool)
	locks := make(map[draft.Side][]reporting.LockedPick)
	matched := 0
	for _, action := range game.Actions {
		if action.Kind != draft.Pick {
			continue
		}
		role := assigned[action.ChampionID]
		if role != "" {
			if roles[action.Side] == nil {
				roles[action.Side] = make(map[reporting.Role]bool)
			}
			if roles[action.Side][role] {
				return nil, invalidRequest
			}
			roles[action.Side][role] = true
			matched++
		}
		locks[action.Side] = append(locks[action.Side], reporting.LockedPick{ChampionID: int(action.ChampionID), AssignedRole: role})
	}
	if matched != len(assigned) {
		return nil, invalidRequest
	}
	return locks, nil
}

func (a api) evidenceSeries(r *http.Request, q evidenceQuery) (appstore.SavedSeries, error) {
	saved, err := a.currentSeries(r, q.revision)
	if err == nil && q.boardID != 0 && q.boardID != saved.ID {
		return appstore.SavedSeries{}, invalidRequest
	}
	return saved, err
}

func latestGame(state draft.Series) draft.Game {
	games := state.Games()
	if len(games) == 0 {
		return draft.Game{}
	}
	return games[len(games)-1]
}

func (q evidenceQuery) historicalFilters() reporting.Filters {
	filters := q.filters
	if q.side != "all" {
		filters.Side = reporting.Side(q.side)
	}
	return filters
}

func (a api) recommendations(w http.ResponseWriter, r *http.Request) error {
	q, err := parseEvidenceQuery(r.URL.RawQuery, true)
	if err != nil {
		return err
	}
	saved, err := a.evidenceSeries(r, q)
	if err != nil {
		return err
	}
	turn, ok := saved.State.Next()
	if !ok {
		return noActiveTurn
	}
	if turn.Kind == draft.Ban && q.role != "" {
		return invalidRequest
	}
	game := latestGame(saved.State)
	opponent, otherSide := game.BlueTeam, draft.Blue
	if turn.Side == draft.Blue {
		opponent, otherSide = game.RedTeam, draft.Red
	}
	target, opposing := turn.Side, otherSide
	phase := PhaseSuggestions{Phase: turn.Phase, Side: turn.Side}
	if turn.Kind == draft.Ban {
		target, opposing = otherSide, turn.Side
		phase.RemainingBans = saved.State.RemainingOwnPhaseTurns()
	}
	locks, err := lockedPicks(game, q.assigned)
	if err != nil {
		return err
	}
	if q.side == "" {
		q.side = string(target)
	}
	ctx := r.Context()
	c, err := a.catalogForSeries(ctx, saved)
	if err != nil {
		return err
	}
	legal, _ := eligibility(saved.State, turn, c)
	report, err := a.reports.Recommendations(ctx, reporting.RecommendationRequest{
		Filters: q.historicalFilters(), Action: reporting.Action(turn.Kind), Role: q.role, Side: reporting.Side(turn.Side),
		TeamKey: string(turn.Team), OpponentKey: string(opponent), EligibleChampionIDs: legal,
		LockedPicks: locks[target], OpposingLockedPicks: locks[opposing],
		IncludePhasePicks: turn.Kind == draft.Pick, RemainingPhaseBans: phase.RemainingBans,
	})
	if err != nil {
		return err
	}
	phase.Picks = nonNil(report.PhasePicks)
	phase.Bans = nonNil(report.PhaseBans)
	role := string(q.role)
	if role == "" {
		role = "all"
	}
	writeJSON(w, http.StatusOK, RecommendationsResult{
		Revision: q.revision, Action: turn.Kind, TeamKey: turn.Team, OpponentKey: opponent,
		Side: q.side, Role: role, Cohort: report.Cohort, RoleFit: report.RoleFit,
		Recommendations: nonNil(report.Recommendations), PhaseSuggestions: phase, Matchups: nonNil(report.Matchups),
	})
	return nil
}

func (a api) matchups(w http.ResponseWriter, r *http.Request) error {
	q, err := parseEvidenceQuery(r.URL.RawQuery, false)
	if err != nil {
		return err
	}
	saved, err := a.evidenceSeries(r, q)
	if err != nil {
		return err
	}
	locks, err := lockedPicks(latestGame(saved.State), q.assigned)
	if err != nil {
		return err
	}
	report, err := a.reports.Matchups(r.Context(), reporting.MatchupRequest{
		Filters: q.historicalFilters(), BlueLockedPicks: locks[draft.Blue], RedLockedPicks: locks[draft.Red],
	})
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, MatchupsResult{Revision: q.revision, Cohort: report.Cohort, Matchups: nonNil(report.Matchups)})
	return nil
}

func nonNil[T any](in []T) []T {
	if in == nil {
		return []T{}
	}
	return in
}
