package draftapi_test

import (
	"fmt"
	"net/http"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/draftapi"
	"riftconsole/internal/reporting"
)

func TestRecommendationsUseLiveTurnAndRoleIndependentEligibility(t *testing.T) {
	a, _, reports := fixture()
	create(t, a)
	wantProblem(t, a, http.MethodGet, recPath+"?revision=0", "", 409, "no_active_turn")
	command(t, a, `{"revision":0,"kind":"start_game","teamKey":"quarry"}`)
	wantProblem(t, a, http.MethodGet, recPath+"?revision=0", "", 409, "stale_revision")
	wantProblem(t, a, http.MethodGet, recPath+"?revision=1&revision=2", "", 400, "invalid_request")
	wantProblem(t, a, http.MethodGet, recPath+"?revision=1&teamKey=grove", "", 400, "invalid_request")
	wantProblem(t, a, http.MethodGet, recPath+"?revision=1&role=mid", "", 400, "invalid_request")

	type recommendationView struct {
		Revision                                 int
		Action, TeamKey, OpponentKey, Side, Role string
		Cohort                                   reporting.Cohort
		PhaseSuggestions                         draftapi.PhaseSuggestions
		Recommendations                          []struct {
			ChampionID int
			Primary    map[string]int
			Cohort     map[string]int
			Why        string
		}
	}
	reports.rank = func(req reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
		if req.Action != reporting.Ban || req.TeamKey != "quarry" || req.OpponentKey != "orchard" || req.Side != reporting.Blue || req.RemainingPhaseBans != 3 || req.Role != "" || req.Filters != (reporting.Filters{Side: reporting.Red}) || len(req.EligibleChampionIDs) != 40 {
			t.Fatalf("ban recommendation request: %+v", req)
		}
		return reporting.RecommendationReport{Cohort: reporting.Cohort{Filters: req.Filters, ResolvedStage: "fixture-stage"}}, nil
	}
	var result recommendationView
	jsonCall(t, a, http.MethodGet, recPath+"?revision=1", "", 200, &result)
	if result.Revision != 1 || result.Side != "red" || result.Role != "all" || result.Action != "ban" || result.TeamKey != "quarry" || result.OpponentKey != "orchard" || result.Recommendations == nil || len(result.Recommendations) != 0 || result.Cohort.ResolvedStage != "fixture-stage" {
		t.Fatalf("ban recommendation response: %+v", result)
	}

	if phase := result.PhaseSuggestions; phase.Phase != "ban1" || phase.Side != "blue" || phase.RemainingBans != 3 || phase.Picks == nil || phase.Bans == nil {
		t.Fatalf("initial ban phase: %+v", phase)
	}
	lock(t, a, 1, "blue", "ban", 901)
	for i, side := range []string{"red", "blue", "red", "blue", "red"} {
		lock(t, a, i+2, side, "ban", 0)
		if i == 0 || i == 2 {
			want := 2 - i/2
			reports.rank = func(req reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
				if req.Side != reporting.Blue || req.RemainingPhaseBans != want || slices.Contains(req.EligibleChampionIDs, 901) {
					t.Fatalf("remaining own bans after skips: %+v, want %d", req, want)
				}
				return reporting.RecommendationReport{}, nil
			}
			jsonCall(t, a, http.MethodGet, fmt.Sprintf("%s?revision=%d", recPath, i+3), "", 200, &result)
			if result.PhaseSuggestions.RemainingBans != want {
				t.Fatalf("remainingBans = %d, want %d", result.PhaseSuggestions.RemainingBans, want)
			}
		}
	}
	board := lock(t, a, 7, "blue", "pick", 902)
	want := make([]int, 0, 38)
	for id := 903; id <= 940; id++ {
		want = append(want, id)
	}
	if !slices.Equal(board.Legal, want) {
		t.Fatalf("board candidate IDs: %v", board.Legal)
	}
	for _, tc := range []struct {
		query, role, side string
		filters           reporting.Filters
		why               reporting.RankingBasis
	}{
		{"role=mid&side=blue&last10=true&competition=international&season=2030&stage=fixture-stage&patch=15.1", "mid", "blue",
			reporting.Filters{Competition: reporting.International, Season: 2030, Stage: "fixture-stage", Patch: "15.1", Side: reporting.Blue, Last10: true}, reporting.TeamRolePicks},
		{"role=all&side=all", "all", "all", reporting.Filters{}, reporting.TeamAllRolePicks},
		{"", "all", "red", reporting.Filters{Side: reporting.Red}, reporting.TeamAllRolePicks},
	} {
		t.Run(tc.query, func(t *testing.T) {
			reports.rank = func(req reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
				role := reporting.Role(tc.role)
				if tc.role == "all" {
					role = ""
				}
				if req.Action != reporting.Pick || req.TeamKey != "orchard" || req.OpponentKey != "quarry" || req.Role != role || req.Filters != tc.filters || !slices.Equal(req.EligibleChampionIDs, want) {
					t.Fatalf("pick recommendation request: %+v", req)
				}
				return reporting.RecommendationReport{
					Cohort:          reporting.Cohort{Filters: req.Filters, ResolvedStage: "fixture-stage", Games: 8},
					Recommendations: []reporting.Recommendation{{ChampionID: 904, ChampionName: "Fixture champion", Primary: reporting.Frequency{N: 2, Total: 5}, Cohort: reporting.Frequency{N: 3, Total: 8}, Why: tc.why}},
				}, nil
			}
			var result recommendationView
			jsonCall(t, a, http.MethodGet, recPath+"?revision=8&"+tc.query, "", 200, &result)
			if result.Revision != 8 || result.Action != "pick" || result.Side != tc.side || result.Role != tc.role || result.TeamKey != "orchard" || result.OpponentKey != "quarry" || result.Cohort.Filters != tc.filters || result.Cohort.Games != 8 || len(result.Recommendations) != 1 {
				t.Fatalf("pick recommendation response: %+v", result)
			}
			rec := result.Recommendations[0]
			if rec.ChampionID != 904 || rec.Why != string(tc.why) || !reflect.DeepEqual(rec.Primary, map[string]int{"n": 2, "N": 5}) || !reflect.DeepEqual(rec.Cohort, map[string]int{"n": 3, "N": 8}) {
				t.Fatalf("pick evidence: %+v", rec)
			}
		})
	}
	reports.rank = func(reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
		return reporting.RecommendationReport{}, fmt.Errorf("hidden dependency details: %w", reporting.ErrInvalidFilter)
	}
	wantProblem(t, a, http.MethodGet, recPath+"?revision=8&competition=unspecified", "", 400, "invalid_filter")
	var live boardView
	jsonCall(t, a, http.MethodGet, itemPath, "", 200, &live)
	if !reflect.DeepEqual(live, board) {
		t.Fatalf("recommendation filters changed the live board: %+v", live)
	}
}

func TestRoleAnnotationsAreScopedToCanonicalLocksAndRevision(t *testing.T) {
	a, store, reports := fixture()
	created := create(t, a)
	other := create(t, a)
	command(t, a, `{"revision":0,"kind":"start_game","teamKey":"orchard"}`)
	for i, side := range []string{"blue", "red", "blue", "red", "blue", "red"} {
		id := 0
		if i == 0 {
			id = 901
		}
		lock(t, a, i+1, side, "ban", id)
	}
	lock(t, a, 7, "blue", "pick", 902)
	lock(t, a, 8, "red", "pick", 903)
	lock(t, a, 9, "red", "pick", 904)
	pick := lock(t, a, 10, "blue", "pick", 905)
	ban := lock(t, a, lock(t, a, 11, "blue", "pick", 906).Revision, "red", "pick", 907)
	if pick.Turn.Side != "blue" || pick.Turn.Kind != "pick" || ban.Turn.Side != "red" || ban.Turn.Kind != "ban" {
		t.Fatal("fixture did not reach both target turns")
	}

	check := func(b boardView, params string, action reporting.Action, locks, opposing []reporting.LockedPick) {
		t.Helper()
		calls := 0
		writes := store.applyCalls
		fit := &reporting.RoleFit{DefinitelyFilled: []reporting.Role{reporting.Bot, reporting.Support}, Basis: "coach_and_observed"}
		reports.rank = func(req reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
			calls++
			role := reporting.Role("")
			team, opponent := "quarry", "orchard"
			if action == reporting.Pick {
				role, team, opponent = reporting.Jungle, "orchard", "quarry"
			}
			if req.Action != action || req.TeamKey != team || req.OpponentKey != opponent || req.Role != role || req.Filters.Side != reporting.Blue ||
				req.Side != reporting.Side(b.Turn.Side) || req.IncludePhasePicks != (action == reporting.Pick) ||
				(action == reporting.Ban && req.RemainingPhaseBans != 2) ||
				!slices.Equal(req.LockedPicks, locks) || !slices.Equal(req.OpposingLockedPicks, opposing) || !slices.Equal(req.EligibleChampionIDs, b.Legal) {
				t.Fatalf("recommendation request = %+v", req)
			}
			return reporting.RecommendationReport{RoleFit: fit}, nil
		}
		var out draftapi.RecommendationsResult
		jsonCall(t, a, http.MethodGet, fmt.Sprintf("%s?revision=%d&boardId=%d&%s", recPath, b.Revision, created.SeriesID, params), "", 200, &out)
		if out.Side != "blue" || !reflect.DeepEqual(out.RoleFit, fit) || calls != 1 || writes != store.applyCalls {
			t.Fatalf("not a read-only recommendation for the Blue historical sample: %+v", out)
		}
	}
	// Both sides can assign the same lane; on a ban the target is the opponent.
	check(ban, "assign=902:bot,903:bot,905:support,906:mid", reporting.Ban, []reporting.LockedPick{
		{ChampionID: 902, AssignedRole: reporting.Bot}, {ChampionID: 905, AssignedRole: reporting.Support}, {ChampionID: 906, AssignedRole: reporting.Mid},
	}, []reporting.LockedPick{{ChampionID: 903, AssignedRole: reporting.Bot}, {ChampionID: 904}, {ChampionID: 907}})
	reports.rank = func(reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
		t.Fatal("invalid annotations reached reporting")
		return reporting.RecommendationReport{}, nil
	}
	for _, req := range []struct {
		name, query string
		status      int
		code        string
	}{
		{"wrong board", fmt.Sprintf("revision=13&boardId=%d&assign=902:bot", other.SeriesID), 400, "invalid_request"},
		{"no board id", "revision=13&assign=902:bot", 400, "invalid_request"},
		{"stale", "revision=12&boardId=1&assign=902:bot", 409, "stale_revision"},
		{"ban not a lock", "revision=13&boardId=1&assign=901:top", 400, "invalid_request"},
		{"unlocked champion", "revision=13&boardId=1&assign=908:top", 400, "invalid_request"},
		{"duplicate lane", "revision=13&boardId=1&assign=902:bot,905:bot", 400, "invalid_request"},
		{"duplicate lock", "revision=13&boardId=1&assign=902:bot,902:mid", 400, "invalid_request"},
		{"not a lane", "revision=13&boardId=1&assign=902:all", 400, "invalid_request"},
	} {
		t.Run(req.name, func(t *testing.T) { wantProblem(t, a, http.MethodGet, recPath+"?"+req.query, "", req.status, req.code) })
	}
	command(t, a, `{"revision":13,"kind":"undo"}`)
	current := command(t, a, `{"revision":14,"kind":"undo"}`)
	wantProblem(t, a, http.MethodGet, recPath+"?revision=15&boardId=1&assign=906:mid", "", 400, "invalid_request")
	check(current, "role=jungle&assign=902:bot,903:bot,905:support", reporting.Pick,
		[]reporting.LockedPick{{ChampionID: 902, AssignedRole: reporting.Bot}, {ChampionID: 905, AssignedRole: reporting.Support}},
		[]reporting.LockedPick{{ChampionID: 903, AssignedRole: reporting.Bot}, {ChampionID: 904}})
}

func TestCoachPlansAndTeamTiersUseSupportedStorageFields(t *testing.T) {
	a, s, _ := fixture()
	create(t, a)
	start := command(t, a, `{"revision":0,"kind":"start_game","teamKey":"orchard"}`)
	blocked := lock(t, a, 1, "blue", "ban", 901)
	wantProblem(t, a, http.MethodPost, plans, `{"choices":[{"side":"blue","kind":"ban","championId":0}]}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, plans, `{"choices":[{"side":"blue","kind":"pick","championId":999}]}`, 400, "unknown_champion")
	wantProblem(t, a, http.MethodPost, plans, `{"name":"unsupported","choices":[{"side":"blue","kind":"ban","championId":901}]}`, 400, "invalid_request")
	if len(s.plans) != 0 {
		t.Fatal("invalid plans reached storage")
	}
	type planView struct {
		PlanID, SeriesID int
		Choices          []actionView
	}
	var plan planView
	jsonCall(t, a, http.MethodPost, plans, `{"choices":[{"side":"red","kind":"pick","championId":901},{"side":"blue","kind":"ban","championId":905}]}`, 201, &plan)
	if plan.PlanID != 1 || plan.SeriesID != 1 || !slices.Equal(plan.Choices, []actionView{{"red", "pick", 901}, {"blue", "ban", 905}}) {
		t.Fatalf("created plan: %+v", plan)
	}
	var listing struct{ Plans []planView }
	jsonCall(t, a, http.MethodGet, plans, "", 200, &listing)
	if len(listing.Plans) != 1 || !reflect.DeepEqual(listing.Plans[0], plan) {
		t.Fatalf("persisted plans: %+v", listing)
	}
	wantProblem(t, a, http.MethodGet, seriesPath+"/42/plans", "", 404, "not_found")

	wantProblem(t, a, http.MethodPut, "/api/v1/draft/teams/missing/tiers/mid", `{"championId":903,"tier":"A"}`, 400, "unknown_catalog_team")
	wantProblem(t, a, http.MethodPut, tiers, `{"championId":999,"tier":"B"}`, 400, "unknown_champion")
	for _, invalid := range []string{"C", "D", "F", "practice", "PRACTICE", " Practice", "Practice ", ""} {
		wantProblem(t, a, http.MethodPut, tiers, fmt.Sprintf(`{"championId":903,"tier":%q}`, invalid), 400, "invalid_request")
	}
	wantProblem(t, a, http.MethodPut, "/api/v1/draft/teams/orchard/tiers/all", `{"championId":903,"tier":"S"}`, 400, "invalid_request")
	if len(s.tiers) != 0 {
		t.Fatal("invalid tiers reached storage")
	}
	type tierView struct {
		TeamKey, Role, Tier string
		ChampionID          int
	}
	var saved tierView
	jsonCall(t, a, http.MethodPut, tiers, `{"championId":903,"tier":"S"}`, 200, &saved)
	if saved != (tierView{"orchard", "mid", "S", 903}) {
		t.Fatalf("saved tier: %+v", saved)
	}
	jsonCall(t, a, http.MethodPut, tiers, `{"championId":903,"tier":"A"}`, 200, &saved)
	wantProblem(t, a, http.MethodPut, tiers, `{"championId":903,"tier":"D","tier":"Practice"}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodGet, tiers+"?role=top", "", 400, "invalid_request")
	const quarryTiers = "/api/v1/draft/teams/quarry/tiers/mid"
	jsonCall(t, a, http.MethodPut, quarryTiers, `{"championId":903,"tier":"Practice"}`, 200, &saved)
	if saved != (tierView{"quarry", "mid", "Practice", 903}) {
		t.Fatalf("saved Practice tier: %+v", saved)
	}
	jsonCall(t, a, http.MethodPut, "/api/v1/draft/teams/orchard/tiers/top", `{"championId":903,"tier":"B"}`, 200, &saved)
	var found struct{ Tiers []tierView }
	jsonCall(t, a, http.MethodGet, tiers, "", 200, &found)
	if !slices.Equal(found.Tiers, []tierView{{"orchard", "mid", "A", 903}}) {
		t.Fatalf("tiers outside team/role or missing upsert: %+v", found)
	}
	jsonCall(t, a, http.MethodGet, quarryTiers, "", 200, &found)
	if !slices.Equal(found.Tiers, []tierView{{"quarry", "mid", "Practice", 903}}) {
		t.Fatalf("listed Practice tier: %+v", found)
	}
	var live boardView
	jsonCall(t, a, http.MethodGet, itemPath, "", 200, &live)
	if live.Revision != start.Revision+1 || !reflect.DeepEqual(live, blocked) {
		t.Fatalf("plans/tiers changed live board: %+v", live)
	}
}
