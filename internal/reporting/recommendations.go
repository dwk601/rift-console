package reporting

import (
	"cmp"
	"context"
	"fmt"
	"slices"
	"strings"

	"github.com/jackc/pgx/v5"
)

type Action string

const (
	Pick Action = "pick"
	Ban  Action = "ban"
)

type RankingBasis string

const (
	TeamRolePicks      RankingBasis = "team_role_picks"
	TeamAllRolePicks   RankingBasis = "team_all_role_picks"
	CohortRolePicks    RankingBasis = "cohort_role_picks"
	CohortAllRolePicks RankingBasis = "cohort_all_role_picks"
	OpponentPicks      RankingBasis = "opponent_picks"
	CohortBans         RankingBasis = "cohort_bans"
	CounterMatchup     RankingBasis = "counter_matchup"
)

const minimumPrimaryGames = 5

type RecommendationRequest struct {
	Filters             Filters
	Action              Action
	Role                Role
	TeamKey             string
	OpponentKey         string
	EligibleChampionIDs []int
	Side                Side
	LockedPicks         []LockedPick
	OpposingLockedPicks []LockedPick
	IncludePhasePicks   bool
	RemainingPhaseBans  int
}

type Recommendation struct {
	ChampionID   int          `json:"championId"`
	ChampionName string       `json:"championName"`
	Primary      Frequency    `json:"primary"`
	Cohort       Frequency    `json:"cohort"`
	Why          RankingBasis `json:"why"`
	OpenRoleFlex []RoleCount  `json:"openRoleFlex,omitempty"`
	Synergy      *Synergy     `json:"synergy,omitempty"`
	Counter      *Counter     `json:"counter,omitempty"`
}

type RecommendationReport struct {
	Cohort          Cohort           `json:"cohort"`
	Recommendations []Recommendation `json:"recommendations"`
	RoleFit         *RoleFit         `json:"roleFit,omitempty"`
	Matchups        []LaneMatchup    `json:"matchups"`
	PhasePicks      []SuggestedPick  `json:"phasePicks"`
	PhaseBans       []Recommendation `json:"phaseBans"`
}

func (r RecommendationRequest) validate() error {
	if err := r.Filters.validate(); err != nil {
		return err
	}
	if !r.keysAgreeWithFilters() {
		return fmt.Errorf("%w: request teams must agree with the filter teams", ErrInvalidFilter)
	}
	switch r.Action {
	case Pick:
		if r.TeamKey == "" || (r.Role != "" && !r.Role.isLane()) {
			return fmt.Errorf("%w: pick ranking requires a team and either a lane or an empty role", ErrInvalidFilter)
		}
	case Ban:
		if r.OpponentKey == "" || r.Role != "" {
			return fmt.Errorf("%w: ban ranking requires an opponent and does not take a role", ErrInvalidFilter)
		}
	default:
		return fmt.Errorf("%w: ranking action must be pick or ban", ErrInvalidFilter)
	}
	if (r.IncludePhasePicks && r.Action != Pick) || r.RemainingPhaseBans < 0 ||
		(r.RemainingPhaseBans > 0 && r.Action != Ban) {
		return fmt.Errorf("%w: phase suggestions must agree with the ranking action", ErrInvalidFilter)
	}
	for _, id := range r.EligibleChampionIDs {
		if id <= 0 {
			return fmt.Errorf("%w: expected positive eligible champion IDs", ErrInvalidFilter)
		}
	}
	if !validBoardLocks(r.LockedPicks, r.OpposingLockedPicks) {
		return fmt.Errorf("%w: expected distinct locked champions and assigned lanes per side", ErrInvalidFilter)
	}
	if r.Side != Blue && r.Side != Red && (r.Side != "" || len(r.OpposingLockedPicks) > 0) {
		return fmt.Errorf("%w: expected the active draft side for matchup evidence", ErrInvalidFilter)
	}
	return nil
}

func (r RecommendationRequest) keysAgreeWithFilters() bool {
	return agrees(r.TeamKey, r.Filters.TeamKey) && agrees(r.OpponentKey, r.Filters.OpponentKey) &&
		!sameTeam(r.TeamKey, r.OpponentKey) && !sameTeam(r.TeamKey, r.Filters.OpponentKey) &&
		!sameTeam(r.OpponentKey, r.Filters.TeamKey)
}

// agrees reports whether a requested team is unset, unconstrained by the filter, or the filter's team.
func agrees(requested, filtered string) bool {
	return requested == "" || filtered == "" || requested == filtered
}

func sameTeam(a, b string) bool {
	return a != "" && a == b
}

func (r Role) isLane() bool {
	switch r {
	case Top, Jungle, Mid, Bot, Support:
		return true
	}
	return false
}

func (s *Service) Recommendations(ctx context.Context, req RecommendationRequest) (RecommendationReport, error) {
	if err := req.validate(); err != nil {
		return RecommendationReport{}, err
	}
	return readReport(ctx, s, func(tx pgx.Tx) (RecommendationReport, error) {
		cohort, games, err := selectCohort(ctx, tx, req.Filters)
		if err != nil {
			return RecommendationReport{}, err
		}
		facts, err := readDraft(ctx, tx, games)
		if err != nil {
			return RecommendationReport{}, err
		}
		primaryFacts := facts
		if req.Action == Ban && (req.Filters.TeamKey != "" || req.Filters.OpponentKey != "") {
			primaryFacts, err = readOpponentPicks(ctx, tx, games, facts, req.OpponentKey)
			if err != nil {
				return RecommendationReport{}, err
			}
		}
		names, err := readChampionNames(ctx, tx, req.EligibleChampionIDs)
		if err != nil {
			return RecommendationReport{}, err
		}
		matchups, err := req.readMatchupEvidence(ctx, tx, games)
		if err != nil {
			return RecommendationReport{}, err
		}
		evidence := rankingEvidence{
			facts: facts, primaryFacts: primaryFacts, names: names, stats: summarizeDraft(facts),
			fit: analyzeRoles(req.LockedPicks, facts), matchups: matchups,
		}
		out := RecommendationReport{
			Cohort: cohort, Recommendations: evidence.rank(req), RoleFit: evidence.fit.summary, Matchups: matchups.board(),
			PhasePicks: []SuggestedPick{}, PhaseBans: []Recommendation{},
		}
		if req.IncludePhasePicks {
			out.PhasePicks = evidence.phasePicks(req, out.Recommendations)
		}
		if req.RemainingPhaseBans > 0 {
			out.PhaseBans = SuggestBanSet(out.Recommendations, req.EligibleChampionIDs, req.RemainingPhaseBans)
		}
		return out, nil
	})
}

func readChampionNames(ctx context.Context, tx pgx.Tx, ids []int) (map[int]string, error) {
	names := make(map[int]string, len(ids))
	if len(ids) == 0 {
		return names, nil
	}
	champions, err := selectRows[Champion](ctx, tx, "champion names", sqlFile("champion_names"), ids)
	if err != nil {
		return nil, err
	}
	for _, c := range champions {
		names[c.ID] = c.Name
	}
	return names, nil
}

func readOpponentPicks(ctx context.Context, tx pgx.Tx, games []game, facts []draftFact, opponent string) ([]draftFact, error) {
	included := make(map[string]bool)
	for _, g := range games {
		if g.TeamKey == opponent {
			included[g.ID] = true
		}
	}
	missing := make([]game, 0)
	for _, g := range games {
		if g.OpponentKey == opponent && !included[g.ID] {
			side := Blue
			if g.Side == Blue {
				side = Red
			}
			missing = append(missing, game{g.ID, side, opponent, g.TeamKey})
		}
	}
	otherSide, err := readDraft(ctx, tx, missing)
	if err != nil {
		return nil, err
	}
	return append(slices.Clone(facts), otherSide...), nil
}

// pickSample counts games, not picks: no champion can be picked twice in one game.
type pickSample struct {
	games map[string]struct{}
	picks map[int]map[string]struct{}
}

// samplePicks collects games with a champion pick by team (any team when empty) in role (any role when empty).
func samplePicks(facts []draftFact, team string, role Role) pickSample {
	sample := pickSample{games: make(map[string]struct{}), picks: make(map[int]map[string]struct{})}
	for _, f := range facts {
		if f.Action != Pick || f.ChampionID == nil || (team != "" && f.TeamKey != team) || (role != "" && f.role() != role) {
			continue
		}
		sample.games[f.GameID] = struct{}{}
		recordGame(sample.picks, *f.ChampionID, f.GameID)
	}
	return sample
}

func (s pickSample) frequency(id int) Frequency {
	return Frequency{N: len(s.picks[id]), Total: len(s.games)}
}

// rankingScope names the team whose picks form the primary sample and the bases labelling both samples.
func rankingScope(req RecommendationRequest) (team string, primary, cohort RankingBasis) {
	switch {
	case req.Action == Ban:
		return req.OpponentKey, OpponentPicks, CohortBans
	case req.Role == "":
		return req.TeamKey, TeamAllRolePicks, CohortAllRolePicks
	default:
		return req.TeamKey, TeamRolePicks, CohortRolePicks
	}
}

type rankingEvidence struct {
	facts, primaryFacts []draftFact
	names               map[int]string
	stats               draftSummary
	fit                 roleAnalysis
	matchups            matchupEvidence
}

func (e rankingEvidence) cohortFrequency(req RecommendationRequest) func(int) Frequency {
	switch {
	case req.Action == Ban:
		return e.stats.ban
	case req.Role == "":
		return samplePicks(e.facts, "", "").frequency
	default:
		return func(id int) Frequency { return e.stats.rolePick(roleChampion{req.Role, id}).Picks }
	}
}

func (e rankingEvidence) phasePicks(req RecommendationRequest, selected []Recommendation) []SuggestedPick {
	ranked := make(map[Role][]Recommendation, len(lanes))
	for _, role := range lanes {
		if role == req.Role {
			ranked[role] = selected
			continue
		}
		laneReq := req
		laneReq.Role = role
		ranked[role] = e.rank(laneReq)
	}
	return SuggestPickSet(ranked, e.fit.placementLanes(), req.EligibleChampionIDs, len(lanes)-len(req.LockedPicks))
}

func (e rankingEvidence) rank(req RecommendationRequest) []Recommendation {
	team, primaryBasis, cohortBasis := rankingScope(req)
	primary := samplePicks(e.primaryFacts, team, req.Role)
	cohortRate := e.cohortFrequency(req)
	usePrimary := len(primary.games) >= minimumPrimaryGames
	basis := cohortBasis
	if usePrimary {
		basis = primaryBasis
	}
	pairs := e.fit.pairEvidence(team, req.Role)
	result := make([]Recommendation, 0, len(req.EligibleChampionIDs))
	seen := make(map[int]bool)
	for _, id := range req.EligibleChampionIDs {
		if seen[id] {
			continue
		}
		seen[id] = true
		observed := e.fit.roles[id]
		counter := e.matchups.counter(id, req.Role, e.fit.rolePlacement)
		if lanes := observed.mask(); counter == nil && lanes != 0 && lanes&^e.fit.filled == 0 {
			continue
		}
		rec := Recommendation{ChampionID: id, ChampionName: e.names[id], Primary: primary.frequency(id), Cohort: cohortRate(id), Why: basis, Synergy: pairs[id], Counter: counter}
		if counter != nil {
			rec.Why = CounterMatchup
		}
		if observed.mask().count() > 1 {
			rec.OpenRoleFlex = observed.in(^e.fit.filled)
		}
		evidence := rec.Cohort.N
		if usePrimary {
			evidence = rec.Primary.N
		}
		if evidence > 0 || rec.Synergy != nil || rec.Counter != nil {
			result = append(result, rec)
		}
	}
	slices.SortFunc(result, func(a, b Recommendation) int {
		return cmp.Or(compareCounter(a.Counter, b.Counter), compareSynergy(a.Synergy, b.Synergy), compareFrequency(a, b, usePrimary))
	})
	return result
}

func compareFrequency(a, b Recommendation, usePrimary bool) int {
	if usePrimary && a.Primary.N != b.Primary.N {
		return cmp.Compare(b.Primary.N, a.Primary.N)
	}
	return cmp.Or(cmp.Compare(b.Cohort.N, a.Cohort.N), displayOrder(a.ChampionName, b.ChampionName),
		cmp.Compare(a.ChampionID, b.ChampionID))
}

// displayOrder sorts names alphabetically, ignoring case, and then by exact spelling.
func displayOrder(a, b string) int {
	return cmp.Or(cmp.Compare(strings.ToLower(a), strings.ToLower(b)), cmp.Compare(a, b))
}
