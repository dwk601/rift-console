package reportapi_test

import (
	"context"
	"encoding/json"
	"errors"
	"math"
	"net/http"
	"net/http/httptest"
	"reflect"
	"testing"

	"riftconsole/internal/reportapi"
	"riftconsole/internal/reporting"
)

type serviceStub struct {
	catalog func(context.Context) (reporting.Catalog, error)
	macro   func(reporting.Filters) (reporting.MacroReport, error)
	league  func(reporting.LeagueRequest) (reporting.LeagueReport, error)
	rosters func(reporting.Filters) (reporting.RosterReport, error)
}

func (s serviceStub) Catalog(ctx context.Context) (reporting.Catalog, error) { return s.catalog(ctx) }
func (s serviceStub) Macro(_ context.Context, f reporting.Filters) (reporting.MacroReport, error) {
	return s.macro(f)
}
func (s serviceStub) League(_ context.Context, req reporting.LeagueRequest) (reporting.LeagueReport, error) {
	return s.league(req)
}
func (s serviceStub) Rosters(_ context.Context, f reporting.Filters) (reporting.RosterReport, error) {
	return s.rosters(f)
}

func TestCatalog(t *testing.T) {
	type contextKey struct{}
	h := reportapi.New(serviceStub{catalog: func(ctx context.Context) (reporting.Catalog, error) {
		if ctx.Value(contextKey{}) != "request" {
			t.Fatal("request context did not reach the service")
		}
		return reporting.Catalog{
			Teams:               []reporting.Team{{Key: "alpha", Name: "Team Alpha", HasLCK: true}},
			Stages:              []reporting.Stage{},
			Patches:             []string{"16.7"},
			Champions:           []reporting.Champion{{ID: 7, Name: "Champion Seven"}},
			LatestDomesticStage: "synthetic-stage",
		}, nil
	}})
	r := httptest.NewRequest(http.MethodGet, "/api/v1/catalog", nil)
	w := httptest.NewRecorder()
	h.ServeHTTP(w, r.WithContext(context.WithValue(r.Context(), contextKey{}, "request")))
	assertJSON(t, w, 200, `{"teams":[{"key":"alpha","name":"Team Alpha","hasLck":true}],"stages":[],
		"patches":["16.7"],"champions":[{"id":7,"name":"Champion Seven"}],"latestDomesticStage":"synthetic-stage"}`)
}

func TestFilteredReports(t *testing.T) {
	const query = "?teamKey=alpha&opponentKey=beta&season=2026&stage=Stage+%2B+One&competition=international&patch=16.7&side=red&last10=true"
	wantFilters := reporting.Filters{TeamKey: "alpha", OpponentKey: "beta", Season: 2026, Stage: "Stage + One",
		Competition: reporting.International, Patch: "16.7", Side: reporting.Red, Last10: true}
	zero, clock := 0.0, 301.0
	red, team := reporting.Red, "alpha"
	for _, tc := range []struct {
		name, target, want string
		service            func(*testing.T) serviceStub
	}{
		{
			name: "macro", target: "/api/v1/macro" + query,
			service: func(t *testing.T) serviceStub {
				return serviceStub{macro: func(f reporting.Filters) (reporting.MacroReport, error) {
					if f != wantFilters {
						t.Fatalf("macro filters = %+v, want %+v", f, wantFilters)
					}
					return reporting.MacroReport{
						Cohort: reporting.Cohort{Games: 1}, GRID: reporting.Coverage{CohortGames: 1},
						OE:        reporting.Coverage{MeasuredGames: 1, CohortGames: 1},
						Snapshots: []reporting.Snapshot{{Minute: 10, Gold: reporting.Mean{Value: &zero, N: 1}}},
						Kills:     []reporting.Kill{}, Objectives: []reporting.Objective{},
						Structures: reporting.StructureReport{
							Coverage: reporting.Coverage{MeasuredGames: 1, CohortGames: 1},
							Events: []reporting.StructureEvent{{GameID: "practice-game", ClockSeconds: &clock,
								Type: "tower", StructureSide: &red, CreditedTeamKey: &team}},
							Control: []reporting.StructureControl{{Type: "tower", Credit: reporting.Frequency{N: 1, Total: 1}}},
						},
					}, nil
				}}
			},
			want: `{"cohort":{"filters":{},"games":1},"gridCoverage":{"measuredGames":0,"cohortGames":1},
				"oeCoverage":{"measuredGames":1,"cohortGames":1},"snapshots":[{"minute":10,"goldDiff":{"value":0,"n":1},
				"xpDiff":{"value":null,"n":0},"csDiff":{"value":null,"n":0}}],"kills":[],"objectives":[],
				"structures":{"coverage":{"measuredGames":1,"cohortGames":1},"events":[{"gameId":"practice-game",
				"clockSeconds":301,"type":"tower","structureSide":"red","creditedTeamKey":"alpha"}],
				"control":[{"type":"tower","credit":{"n":1,"N":1},"uncredited":0}]}}`,
		},
		{
			name: "league", target: "/api/v1/league" + query + "&comparePatch=16.6",
			service: func(t *testing.T) serviceStub {
				return serviceStub{league: func(req reporting.LeagueRequest) (reporting.LeagueReport, error) {
					if req.Filters != wantFilters || req.ComparePatch != "16.6" {
						t.Fatalf("league request = %+v", req)
					}
					return reporting.LeagueReport{
						Draft:  reporting.DraftStats{RolePicks: []reporting.RolePick{}, Bans: []reporting.ChampionBan{}},
						Series: []reporting.Series{}, SeriesRecords: []reporting.SeriesRecord{},
						Comparison: &reporting.PatchComparison{
							Previous:  reporting.Cohort{Filters: reporting.Filters{Patch: "16.6"}},
							RolePicks: []reporting.RolePickDelta{}, Bans: []reporting.BanDelta{},
						},
					}, nil
				}}
			},
			want: `{"cohort":{"filters":{},"games":0},"draft":{"rolePicks":[],"bans":[]},"series":[],"seriesRecords":[],
				"comparison":{"previous":{"filters":{"patch":"16.6"},"games":0},"rolePicks":[],"bans":[]}}`,
		},
		{
			name: "rosters", target: "/api/v1/rosters?teamKey=alpha&last10=false",
			service: func(t *testing.T) serviceStub {
				return serviceStub{rosters: func(f reporting.Filters) (reporting.RosterReport, error) {
					if f != (reporting.Filters{TeamKey: "alpha"}) {
						t.Fatalf("roster filters = %+v, want team alpha and service defaults", f)
					}
					return reporting.RosterReport{
						Roles: []reporting.RoleRoster{{TeamKey: "alpha", Role: reporting.Top, Handle: "synthetic-top", Games: 2}},
						Players: []reporting.PlayerRoster{{TeamKey: "alpha", Handle: "synthetic-top", Games: 2, MeasuredGames: 1,
							KDA:       &reporting.PlayerKDA{Kills: 1},
							Champions: []reporting.PlayedChampion{{ChampionID: 7, Wins: reporting.Frequency{Total: 1}}}}},
					}, nil
				}}
			},
			want: `{"cohort":{"filters":{},"games":0},"roles":[{"teamKey":"alpha","role":"top","handle":"synthetic-top","games":2}],
				"players":[{"teamKey":"alpha","handle":"synthetic-top","games":2,"measuredGames":1,
				"kda":{"kills":1,"deaths":0,"assists":0,"ratio":null},"champions":[{"championId":7,"wins":{"n":0,"N":1}}]}]}`,
		},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := httptest.NewRecorder()
			reportapi.New(tc.service(t)).ServeHTTP(w, httptest.NewRequest(http.MethodGet, tc.target, nil))
			assertJSON(t, w, 200, tc.want)
		})
	}
}

func TestRequestErrors(t *testing.T) {
	// These requests must fail before the real reporting service needs a database.
	h := reportapi.New(reporting.New(nil))
	for _, tc := range []struct {
		name, method, target string
		status               int
		want                 string
	}{
		{"recommendations not exposed", "GET", "/api/v1/recommendations", 404, `{"code":"not_found","message":"Report not found."}`},
		{"write", "POST", "/api/v1/league", 405, `{"code":"method_not_allowed","message":"Only GET is allowed."}`},
		{"malformed escape", "GET", "/api/v1/macro?teamKey=alpha&stage=%ZZ", 400, `{"code":"invalid_query","message":"Malformed query string."}`},
		{"duplicate", "GET", "/api/v1/rosters?teamKey=alpha&teamKey=beta", 400, `{"code":"invalid_query","message":"Query parameters must not be repeated."}`},
		{"unknown key", "GET", "/api/v1/league?team=alpha", 400, `{"code":"invalid_query","message":"Unsupported query parameter."}`},
		{"catalog filter", "GET", "/api/v1/catalog?teamKey=alpha", 400, `{"code":"invalid_query","message":"Catalog does not accept query parameters."}`},
		{"compare outside league", "GET", "/api/v1/macro?teamKey=alpha&comparePatch=16.6", 400, `{"code":"invalid_query","message":"Unsupported query parameter."}`},
		{"invalid season", "GET", "/api/v1/rosters?season=not-a-year", 400, `{"code":"invalid_query","message":"season must be an integer."}`},
		{"invalid last10", "GET", "/api/v1/league?last10=maybe", 400, `{"code":"invalid_query","message":"last10 must be a boolean."}`},
		{"macro needs a team", "GET", "/api/v1/macro", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h needs two teams", "GET", "/api/v1/h2h?season=2025&teamKey=alpha", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h teams must differ", "GET", "/api/v1/h2h?season=2025&teamKey=alpha&opponentKey=alpha", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h needs a window", "GET", "/api/v1/h2h?teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h last ten only in 2026", "GET", "/api/v1/h2h?season=2025&last10=true&teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h 2026 needs last ten", "GET", "/api/v1/h2h?season=2026&teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h is domestic", "GET", "/api/v1/h2h?competition=international&season=2025&teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h is not side-specific", "GET", "/api/v1/h2h?side=red&season=2025&teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h cannot narrow the window", "GET", "/api/v1/h2h?patch=15.8&season=2025&teamKey=alpha&opponentKey=beta", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"h2h route is read-only", "POST", "/api/v1/h2h", 405, `{"code":"method_not_allowed","message":"Only GET is allowed."}`},

		{"comparison needs distinct patches", "GET", "/api/v1/league?patch=16.7&comparePatch=16.7", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
		{"invalid service filter", "GET", "/api/v1/rosters?side=green", 400, `{"code":"invalid_filter","message":"Invalid report filters."}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			w := httptest.NewRecorder()
			h.ServeHTTP(w, httptest.NewRequest(tc.method, tc.target, nil))
			assertJSON(t, w, tc.status, tc.want)
			if tc.status == 405 && w.Header().Get("Allow") != "GET" {
				t.Errorf("Allow = %q, want GET", w.Header().Get("Allow"))
			}
		})
	}
}

func TestInternalErrorsAreSafe(t *testing.T) {
	notJSON := math.NaN()
	for _, tc := range []struct {
		name   string
		report reporting.MacroReport
		err    error
	}{
		{name: "service", err: errors.New("synthetic private failure detail")},
		{name: "serialization", report: reporting.MacroReport{
			Snapshots: []reporting.Snapshot{{Gold: reporting.Mean{Value: &notJSON}}},
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			h := reportapi.New(serviceStub{macro: func(reporting.Filters) (reporting.MacroReport, error) {
				return tc.report, tc.err
			}})
			w := httptest.NewRecorder()
			h.ServeHTTP(w, httptest.NewRequest(http.MethodGet, "/api/v1/macro?teamKey=alpha", nil))
			assertJSON(t, w, 500, `{"code":"internal_error","message":"Report unavailable."}`)
		})
	}
}

func assertJSON(t *testing.T, w *httptest.ResponseRecorder, status int, want string) {
	t.Helper()
	if w.Code != status || w.Header().Get("Content-Type") != "application/json" || w.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("status = %d (want %d), headers = %v, body = %s", w.Code, status, w.Header(), w.Body)
	}
	var wantJSON, gotJSON any
	if err := json.Unmarshal([]byte(want), &wantJSON); err != nil {
		t.Fatalf("invalid expected JSON: %v", err)
	}
	if err := json.Unmarshal(w.Body.Bytes(), &gotJSON); err != nil || !reflect.DeepEqual(gotJSON, wantJSON) {
		t.Fatalf("body = %s, want %s (decode: %v)", w.Body, want, err)
	}
}
