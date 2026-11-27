package reporting_test

import (
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"

	"riftconsole/internal/reportapi"
	"riftconsole/internal/reporting"
)

func TestH2HComparesIndependentTeamEvidence(t *testing.T) {
	team := result{[]any{true, 2025, "", "", "alpha", "", "", false}, [][]any{
		{"shared", "blue", "alpha", "beta"}, {"alpha-only", "red", "alpha", "gamma"}, {"alpha-no-own-bans", "blue", "alpha", "delta"},
	}}
	opponent := result{[]any{true, 2025, "", "", "beta", "", "", false}, [][]any{
		{"shared", "red", "beta", "alpha"}, {"beta-only", "blue", "beta", "delta"},
	}}
	teamScope := []any{[]string{"shared", "alpha-only", "alpha-no-own-bans"}, []string{"blue", "red", "blue"}}
	opponentScope := []any{[]string{"shared", "beta-only"}, []string{"red", "blue"}}
	s := service(t, team, opponent, result{
		[]any{[]string{"shared", "shared", "alpha-only", "alpha-only", "alpha-no-own-bans", "alpha-no-own-bans", "beta-only", "beta-only"},
			[]string{"blue", "red", "red", "blue", "blue", "red", "blue", "red"}},
		[][]any{
			{"shared", "alpha", "blue", "pick", 11, "Middle", true},
			{"shared", "alpha", "blue", "pick", 17, "Top", true},
			{"shared", "alpha", "blue", "ban", 31, nil, false},
			{"shared", "beta", "red", "pick", 15, "Mid", false},
			{"shared", "beta", "red", "ban", 41, nil, false},
			{"shared", "beta", "red", "ban", 42, nil, false},
			{"alpha-only", "alpha", "red", "pick", 16, "Mid", false},
			{"alpha-only", "alpha", "red", "ban", 31, nil, false},
			{"alpha-only", "gamma", "blue", "pick", 11, "Mid", true},
			{"alpha-only", "gamma", "blue", "ban", nil, nil, false},
			{"alpha-no-own-bans", "alpha", "blue", "pick", 11, "Mid", false},
			{"alpha-no-own-bans", "delta", "red", "ban", 42, nil, false},
			{"beta-only", "beta", "blue", "pick", 11, "Mid", true},
			{"beta-only", "beta", "blue", "pick", 17, "Sup", true},
			{"beta-only", "beta", "blue", "ban", 43, nil, false},
			{"beta-only", "delta", "red", "ban", 31, nil, false},
			{"beta-only", "delta", "red", "ban", 42, nil, false},
		},
	}, result{nil, [][]any{{true}}},
		result{teamScope, [][]any{{10, 2, 0.0, 1, nil, 0, nil, 0}}},
		result{teamScope, [][]any{{true, false, true, nil, nil}, {false, false, nil, false, nil}}},
		result{[]any{teamScope[0]}, [][]any{{1}}},
		result{opponentScope, [][]any{{10, 1, -25.0, 1, nil, 0, nil, 0}}},
		result{opponentScope, [][]any{{false, true, nil, nil, nil}}},
		result{[]any{opponentScope[0]}, [][]any{{0}}},
	)
	got := callH2H(t, s, "?season=2025&teamKey=alpha&opponentKey=beta")
	a, b := got.Team, got.Opponent
	if a.Cohort != (reporting.Cohort{Games: 3, Filters: reporting.Filters{Competition: reporting.Domestic, Season: 2025, TeamKey: "alpha"}}) ||
		b.Cohort != (reporting.Cohort{Games: 2, Filters: reporting.Filters{Competition: reporting.Domestic, Season: 2025, TeamKey: "beta"}}) {
		t.Fatalf("cohorts = %+v, %+v", a.Cohort, b.Cohort)
	}
	if !reflect.DeepEqual(got.SharedComfort, []reporting.SharedPick{
		{Role: reporting.Mid, ChampionID: 11, TeamPicks: ratio(2, 3), OpponentPicks: ratio(1, 2)},
	}) || !reflect.DeepEqual(a.RolePicks, []reporting.RolePick{
		{Role: reporting.Mid, ChampionID: 11, Picks: ratio(2, 3), Wins: ratio(1, 2)},
		{Role: reporting.Mid, ChampionID: 16, Picks: ratio(1, 3), Wins: ratio(0, 1)},
		{Role: reporting.Top, ChampionID: 17, Picks: ratio(1, 1), Wins: ratio(1, 1)},
	}) {
		t.Fatalf("shared comfort = %+v, alpha role picks = %+v", got.SharedComfort, a.RolePicks)
	}
	ban := func(id, n, total int) reporting.ChampionBan {
		return reporting.ChampionBan{ChampionID: id, Bans: ratio(n, total)}
	}
	for _, check := range []struct {
		got              reporting.BanEvidence
		measured, cohort int
		bans             []reporting.ChampionBan
	}{
		{a.BansByTeam, 2, 3, []reporting.ChampionBan{ban(31, 2, 2)}},
		{a.BansAgainstTeam, 3, 3, []reporting.ChampionBan{ban(42, 2, 3), ban(41, 1, 3)}},
		{b.BansByTeam, 2, 2, []reporting.ChampionBan{ban(41, 1, 2), ban(42, 1, 2), ban(43, 1, 2)}},
		{b.BansAgainstTeam, 2, 2, []reporting.ChampionBan{ban(31, 2, 2), ban(42, 1, 2)}},
	} {
		if check.got.Coverage != (reporting.Coverage{MeasuredGames: check.measured, CohortGames: check.cohort}) || !reflect.DeepEqual(check.got.Bans, check.bans) {
			t.Fatalf("ban evidence = %+v, want %d/%d measured games and bans %+v", check.got, check.measured, check.cohort, check.bans)
		}
	}
	if got.Sources != (reporting.H2HSources{Picks: "Leaguepedia", Bans: "Leaguepedia", Scouting: "Oracle's Elixir", Events: "Clean GRID"}) ||
		a.Events.Status != "available" || a.Events.Coverage != (reporting.Coverage{MeasuredGames: 1, CohortGames: 3}) ||
		b.Events.Status != "no_clean_grid_games" || b.Events.Coverage != (reporting.Coverage{CohortGames: 2}) {
		t.Fatalf("sources = %+v, event coverage = %+v, %+v", got.Sources, a.Events, b.Events)
	}
	if a.Scouting.Coverage != (reporting.Coverage{MeasuredGames: 2, CohortGames: 3}) ||
		a.Scouting.Firsts != (reporting.FirstObjectives{Blood: ratio(1, 2), Tower: ratio(0, 2), Dragon: ratio(1, 1), Herald: ratio(0, 1)}) ||
		b.Scouting.Firsts.Blood != ratio(0, 1) || b.Scouting.Firsts.Tower != ratio(1, 1) {
		t.Fatalf("scouting = %+v, %+v", a.Scouting, b.Scouting)
	}
	if len(a.Scouting.Snapshots) != 1 || a.Scouting.Snapshots[0].Gold.N != 1 || a.Scouting.Snapshots[0].Gold.Value == nil ||
		*a.Scouting.Snapshots[0].Gold.Value != 0 || a.Scouting.Snapshots[0].XP != (reporting.Mean{}) {
		t.Fatalf("snapshots = %+v", a.Scouting.Snapshots)
	}
}

func TestH2HScoutsWithoutGRIDAndDoesNotWidenEmptySamples(t *testing.T) {
	for _, tc := range []struct {
		name, query, status string
		season              int
		last10              bool
	}{
		{"last ten", "season=2026&last10=true", "outside_grid_coverage", 2026, true},
		{"no GRID view", "season=2025", "grid_unavailable", 2025, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			selected := []any{[]string{"a"}, []string{"red"}}
			results := []result{
				{[]any{true, tc.season, "", "", "alpha", "", "", tc.last10}, [][]any{{"a", "red", "alpha", "gamma"}}},
				{args: []any{true, tc.season, "", "", "beta", "", "", tc.last10}},
				{args: []any{[]string{"a", "a"}, []string{"red", "blue"}}},
			}
			if tc.season == 2025 {
				results = append(results, result{nil, [][]any{{false}}})
			}
			results = append(results, result{selected, [][]any{{10, 1, 200.0, 1, nil, 0, nil, 0}}},
				result{selected, [][]any{{true, nil, nil, nil, nil}}})
			got := callH2H(t, service(t, results...), "?teamKey=alpha&opponentKey=beta&"+tc.query)
			if got.Team.Cohort.Games != 1 || got.Team.Cohort.Filters.Last10 != tc.last10 || got.Opponent.Cohort.Filters.Last10 != tc.last10 ||
				string(got.Team.Events.Status) != tc.status || got.Team.Events.Coverage != (reporting.Coverage{CohortGames: 1}) ||
				got.Team.Scouting.Coverage.MeasuredGames != 1 || got.Team.Scouting.Firsts.Blood != ratio(1, 1) {
				t.Fatalf("team without events = %+v", got.Team)
			}
			if got.Opponent.Cohort.Games != 0 || got.Opponent.Events.Status != "no_games" || got.Opponent.Events.Coverage != (reporting.Coverage{}) ||
				!reflect.DeepEqual(got.Opponent.RolePicks, []reporting.RolePick{}) || !reflect.DeepEqual(got.SharedComfort, []reporting.SharedPick{}) ||
				!reflect.DeepEqual(got.Opponent.Scouting.Snapshots, []reporting.Snapshot{}) || got.Opponent.Scouting.Firsts != (reporting.FirstObjectives{}) {
				t.Fatalf("empty opponent = %+v; shared comfort = %+v", got.Opponent, got.SharedComfort)
			}
		})
	}
}

func callH2H(t *testing.T, s *reporting.Service, query string) reporting.H2HReport {
	t.Helper()
	w := httptest.NewRecorder()
	reportapi.New(s).ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/v1/h2h"+query, nil))
	if w.Code != http.StatusOK || w.Header().Get("Content-Type") != "application/json" || w.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("H2H status = %d, headers = %v, body = %s", w.Code, w.Header(), w.Body)
	}
	var report reporting.H2HReport
	if err := json.Unmarshal(w.Body.Bytes(), &report); err != nil {
		t.Fatal(err)
	}
	return report
}
