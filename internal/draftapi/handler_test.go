package draftapi_test

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"slices"
	"strings"
	"testing"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/draftapi"
	"riftconsole/internal/reporting"
)

const (
	seriesPath   = "/api/v1/draft/series"
	itemPath     = seriesPath + "/1"
	commands     = itemPath + "/commands"
	plans        = itemPath + "/plans"
	simulate     = itemPath + "/simulate"
	recPath      = itemPath + "/recommendations"
	matchupsPath = itemPath + "/matchups"
	tiers        = "/api/v1/draft/teams/orchard/tiers/mid"
)

func TestSeriesLifecycle(t *testing.T) {
	a, _, _ := fixture()
	start := create(t, a)
	if start.Revision != 0 || start.SeriesID != 1 || start.Format != 3 || !start.CanStartGame || start.Games == nil || start.Turn != nil || start.Teams != [2]string{"orchard", "quarry"} {
		t.Fatalf("created board: %+v", start)
	}
	b := command(t, a, `{"revision":0,"kind":"start_game","teamKey":"orchard"}`)
	if b.Revision != 1 || !b.CanSkipBan || b.CanUndo || b.CanStartGame || len(b.Legal) != 40 || b.Ineligible == nil {
		t.Fatalf("first game: %+v", b)
	}

	turns := []struct{ sides, phase, kind string }{
		{"BRBRBR", "ban1", "ban"}, {"BRRBBR", "pick1", "pick"},
		{"RBRB", "ban2", "ban"}, {"RBBR", "pick2", "pick"},
	}
	step := 0
	for _, block := range turns {
		for _, ch := range block.sides {
			step++
			side, team := "blue", "orchard"
			if ch == 'R' {
				side, team = "red", "quarry"
			}
			want := turnView{step, side, block.kind, block.phase, team}
			if b.Turn == nil || *b.Turn != want || b.Revision != step || b.CanSkipBan != (block.kind == "ban") {
				t.Fatalf("turn %+v, want %+v (revision %d, skip %v)", b.Turn, want, b.Revision, b.CanSkipBan)
			}
			id := 900 + step
			if step == 1 {
				id = 0
			}
			b = lock(t, a, step, side, block.kind, id)
			if got := b.Games[0].Actions; len(got) != step || got[step-1] != (actionView{side, block.kind, id}) {
				t.Fatalf("step %d persisted actions: %+v", step, got)
			}
		}
	}
	if b.Revision != 21 || b.Turn != nil || !b.CanFinishGame || !b.CanUndo || b.CanStartGame || len(b.Legal) != 0 {
		t.Fatalf("draft after 20 turns: %+v", b)
	}
	b = command(t, a, `{"revision":21,"kind":"record_winner","teamKey":"orchard"}`)
	if b.Score != [2]int{1, 0} || b.Games[0].Winner != "orchard" || b.CanFinishGame || !b.CanStartGame || b.CanUndo {
		t.Fatalf("recorded result: %+v", b)
	}
	b = command(t, a, `{"revision":22,"kind":"start_game","teamKey":"quarry"}`)
	if b.Revision != 23 || b.Turn == nil || b.Turn.TeamKey != "quarry" || len(b.Games) != 2 || b.Games[1].Blue != "quarry" || b.Games[1].Red != "orchard" {
		t.Fatalf("started game 2 with swapped sides: %+v", b)
	}
	if !slices.Contains(b.Legal, 902) || slices.Contains(b.Legal, 907) || b.reason(907) != "fearless" {
		t.Fatalf("prior bans and picks not distinguished: legal %v; excluded %+v", b.Legal, b.Ineligible)
	}
	wantProblem(t, a, http.MethodPost, commands, apply(23, "blue", "ban", 907), 409, "fearless")
	b = lock(t, a, 23, "blue", "ban", 902)
	if b.reason(902) != "champion_used" || b.reason(907) != "fearless" {
		t.Fatalf("game 2 board locks: %+v", b.Ineligible)
	}
	wantProblem(t, a, http.MethodPost, commands, apply(24, "red", "ban", 902), 409, "champion_used")

	for i, side := range []string{"red", "blue", "red", "blue", "red"} {
		lock(t, a, 24+i, side, "ban", 0)
	}
	wantProblem(t, a, http.MethodPost, commands, apply(29, "blue", "pick", 0), 400, "invalid_champion")
	b = lock(t, a, 29, "blue", "pick", 921)
	if b.reason(921) != "champion_used" || b.reason(912) != "fearless" || slices.Contains(b.Legal, 912) {
		t.Fatalf("locks on a pick turn: %+v", b.Ineligible)
	}
	wantProblem(t, a, http.MethodPost, commands, apply(30, "red", "pick", 912), 409, "fearless")
	for i, side := range []string{"red", "red", "blue", "blue", "red", "red", "blue", "red", "blue", "red", "blue", "blue", "red"} {
		kind, id := "pick", 922+i
		if i >= 5 && i <= 8 {
			kind, id = "ban", 0
		}
		lock(t, a, 30+i, side, kind, id)
	}
	b = command(t, a, `{"revision":43,"kind":"record_winner","teamKey":"orchard"}`)
	if b.Revision != 44 || b.Score != [2]int{2, 0} || b.Winner != "orchard" || b.CanStartGame || b.CanUndo {
		t.Fatalf("finished series: %+v", b)
	}
	wantProblem(t, a, http.MethodPost, commands, `{"revision":44,"kind":"start_game","teamKey":"quarry"}`, 409, "series_complete")
	var listing struct{ Series []boardView }
	jsonCall(t, a, http.MethodGet, seriesPath, "", 200, &listing)
	if len(listing.Series) != 1 || listing.Series[0].SeriesID != 1 || listing.Series[0].Revision != 44 {
		t.Fatalf("resume listing: %+v", listing)
	}
	var resumed boardView
	if got := jsonCall(t, a, http.MethodGet, itemPath, "", 200, &resumed); resumed.Revision != 44 || resumed.Games[1].Winner != "orchard" || len(resumed.Games[1].Actions) != 20 || got.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("resumed board: %+v", resumed)
	}
}

func TestCommandsAndSimulationRejectWithoutChangingLiveBoard(t *testing.T) {
	a, s, reports := fixture()
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","missing"]}`, 400, "unknown_catalog_team")
	if len(s.series) != 0 {
		t.Fatal("unknown team reached storage")
	}
	create(t, a)
	for _, tc := range []struct {
		body string
		code string
	}{
		{`{"kind":"start_game","teamKey":"orchard"}`, "invalid_request"},
		{`{"revision":0,"kind":"start_game","teamKey":"missing"}`, "unknown_catalog_team"},
		{`{"revision":0,"kind":"undo","Kind":"start_game","teamKey":"orchard"}`, "invalid_request"},
		{`{"revision":0,"kind":"start_game","teamKey":"orchard","action":null}`, "invalid_request"},
	} {
		wantProblem(t, a, http.MethodPost, commands, tc.body, 400, tc.code)
	}
	if s.applyCalls != 0 {
		t.Fatal("bad request reached write method")
	}
	command(t, a, `{"revision":0,"kind":"start_game","teamKey":"orchard"}`)
	wantProblem(t, a, http.MethodPost, commands, `{"revision":1,"kind":"start_game","teamKey":"quarry"}`, 409, "game_in_progress")
	wantProblem(t, a, http.MethodPost, commands, `{"revision":1,"kind":"record_winner","teamKey":"quarry"}`, 409, "draft_incomplete")
	wantProblem(t, a, http.MethodPost, commands, apply(1, "red", "ban", 901), 409, "wrong_turn")
	writes := s.applyCalls
	wantProblem(t, a, http.MethodPost, commands, apply(1, "blue", "ban", 999), 400, "unknown_champion")
	wantProblem(t, a, http.MethodPost, commands, `{"revision":1,"kind":"apply","action":{"side":"blue","kind":"ban"}}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, commands, `{"revision":1,"kind":"apply","action":{"side":"blue","kind":"ban","championId":901,"championId":0}}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, commands+"?role=mid", apply(1, "blue", "ban", 901), 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, commands, `{"revision":0,"kind":"undo"}`, 409, "stale_revision")
	if s.applyCalls != writes {
		t.Fatal("bad action reached the write method")
	}
	reports.catalog.Teams = reports.catalog.Teams[:1]
	wantProblem(t, a, http.MethodPost, commands, apply(1, "blue", "ban", 901), 400, "unknown_catalog_team")
	if s.applyCalls != writes {
		t.Fatal("write attempted after team left catalog")
	}
	reports.catalog.Teams = append(reports.catalog.Teams, reporting.Team{Key: "quarry"})
	b := lock(t, a, 1, "blue", "ban", 901)
	if b.reason(901) != "champion_used" || !b.CanUndo {
		t.Fatalf("ban did not lock champion: %+v", b)
	}
	b = command(t, a, `{"revision":2,"kind":"undo"}`)
	if b.Revision != 3 || b.Turn == nil || b.Turn.Step != 1 || !slices.Contains(b.Legal, 901) || b.CanUndo {
		t.Fatalf("undo did not release lock: %+v", b)
	}
	const branch = `[{"side":"blue","kind":"ban","championId":901},{"side":"red","kind":"ban","championId":0}]`
	wantProblem(t, a, http.MethodPost, simulate, `{"revision":2,"actions":`+branch+`}`, 409, "stale_revision")
	wantProblem(t, a, http.MethodPost, simulate, `{"revision":3,"actions":[{"side":"blue","kind":"ban","championId":999}]}`, 400, "unknown_champion")
	wantProblem(t, a, http.MethodPost, simulate, `{"revision":3,"actions":[{"side":"blue","kind":"ban","championId":901},{"side":"red","kind":"ban","championId":901}]}`, 409, "champion_used")
	var result struct {
		BaseRevision int
		Board        boardView
	}
	jsonCall(t, a, http.MethodPost, simulate, `{"revision":3,"actions":`+branch+`}`, 200, &result)
	if result.BaseRevision != 3 || result.Board.Revision != 5 || result.Board.Turn == nil || result.Board.Turn.Step != 3 || !slices.Equal(result.Board.Games[0].Actions, []actionView{{"blue", "ban", 901}, {"red", "ban", 0}}) || result.Board.reason(901) != "champion_used" {
		t.Fatalf("simulation: %+v", result)
	}
	var live boardView
	jsonCall(t, a, http.MethodGet, itemPath, "", 200, &live)
	if live.Revision != 3 || live.Turn == nil || live.Turn.Step != 1 || !slices.Contains(live.Legal, 901) || len(live.Games[0].Actions) != 0 {
		t.Fatalf("simulation changed live board: %+v", live)
	}

	s.commandErr = draft.ErrStaleRevision
	wantProblem(t, a, http.MethodPost, commands, apply(3, "blue", "ban", 901), 409, "stale_revision")
	if s.lastExpected != 3 {
		t.Fatalf("expected revision not forwarded to atomic write: %d", s.lastExpected)
	}
}

func create(t *testing.T, a http.Handler) boardView {
	t.Helper()
	var b boardView
	jsonCall(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","quarry"]}`, 201, &b)
	return b
}

func command(t *testing.T, a http.Handler, body string) boardView {
	t.Helper()
	var b boardView
	jsonCall(t, a, http.MethodPost, commands, body, 200, &b)
	return b
}

func lock(t *testing.T, a http.Handler, revision int, side, kind string, id int) boardView {
	t.Helper()
	return command(t, a, apply(revision, side, kind, id))
}

func apply(revision int, side, kind string, id int) string {
	return fmt.Sprintf(`{"revision":%d,"kind":"apply","action":{"side":%q,"kind":%q,"championId":%d}}`, revision, side, kind, id)
}

type actionView struct {
	Side, Kind string
	ChampionID int
}

type turnView struct {
	Step                       int
	Side, Kind, Phase, TeamKey string
}

type boardView struct {
	Format, SeriesID, Revision                       int
	Teams                                            [2]string
	Score                                            [2]int
	Winner                                           string    `json:"winnerTeamKey"`
	Turn                                             *turnView `json:"nextTurn"`
	Legal                                            []int     `json:"legalChampionIds"`
	CanUndo, CanSkipBan, CanStartGame, CanFinishGame bool
	Ineligible                                       []struct {
		ChampionID int
		Reason     string
	}
	Games []struct {
		Blue    string `json:"blueTeamKey"`
		Red     string `json:"redTeamKey"`
		Winner  string `json:"winnerTeamKey"`
		Actions []actionView
	}
}

func (b boardView) reason(id int) string {
	for _, e := range b.Ineligible {
		if e.ChampionID == id {
			return e.Reason
		}
	}
	return ""
}

func jsonCall(t *testing.T, a http.Handler, method, path, body string, status int, out any) *httptest.ResponseRecorder {
	t.Helper()
	r := httptest.NewRequest(method, path, strings.NewReader(body))
	if body != "" {
		r.Header.Set("Content-Type", "application/json")
	}
	w := httptest.NewRecorder()
	a.ServeHTTP(w, r)
	if w.Code != status || w.Header().Get("Content-Type") != "application/json" {
		t.Fatalf("%s %s returned %d %s: %s; want %d JSON", method, path, w.Code, w.Header().Get("Content-Type"), w.Body, status)
	}
	if err := json.Unmarshal(w.Body.Bytes(), out); err != nil {
		t.Fatal(err)
	}
	return w
}

func wantProblem(t *testing.T, a http.Handler, method, path, body string, status int, code string) {
	t.Helper()
	var p struct{ Code, Message string }
	w := jsonCall(t, a, method, path, body, status, &p)
	if p.Code != code || p.Message == "" || strings.Contains(w.Body.String(), "hidden dependency details") {
		t.Fatalf("error for %s %s: %s", method, path, w.Body)
	}
}

func TestRequestErrorsAreBoundedAndSafe(t *testing.T) {
	a, s, r := fixture()
	wantProblem(t, a, http.MethodGet, seriesPath+"/42", "", 404, "not_found")
	wantProblem(t, a, http.MethodGet, seriesPath+"/oops", "", 400, "invalid_request")
	wantProblem(t, a, http.MethodGet, commands, "", 405, "method_not_allowed")
	wantProblem(t, a, http.MethodGet, seriesPath+"/1/raw", "", 404, "not_found")
	wantProblem(t, a, http.MethodPost, seriesPath+"//1/commands", `{"revision":0,"kind":"start_game","teamKey":"orchard"}`, 404, "not_found")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","quarry"],"note":"unsupported"}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","quarry"]}{}`, 400, "invalid_request")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","`+strings.Repeat("a", 20_000)+`"]}`, 413, "body_too_large")
	wantProblem(t, a, http.MethodPost, seriesPath, "", 415, "unsupported_media_type")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":4,"teams":["orchard","quarry"]}`, 400, "invalid_format")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["quarry","quarry"]}`, 400, "invalid_team")
	r.err = errors.New("hidden dependency details")
	wantProblem(t, a, http.MethodPost, seriesPath, `{"format":3,"teams":["orchard","quarry"]}`, 500, "internal_error")
	if len(s.series) != 0 {
		t.Fatal("invalid setup persisted a series")
	}
	r.err = nil
	create(t, a)
	s.commandErr = errors.New("hidden dependency details")
	wantProblem(t, a, http.MethodPost, commands, `{"revision":0,"kind":"start_game","teamKey":"orchard"}`, 500, "internal_error")
}

func fixture() (http.Handler, *memoryStore, *syntheticReports) {
	s := &memoryStore{series: make(map[appstore.SeriesID]draft.Series)}
	r := &syntheticReports{catalog: reporting.Catalog{Teams: []reporting.Team{{Key: "orchard"}, {Key: "quarry"}, {Key: "grove"}}}}
	for id := 940; id >= 901; id-- {
		r.catalog.Champions = append(r.catalog.Champions, reporting.Champion{ID: id})
	}
	return draftapi.New(s, r), s, r
}

type syntheticReports struct {
	catalog  reporting.Catalog
	err      error
	rank     func(reporting.RecommendationRequest) (reporting.RecommendationReport, error)
	matchups func(reporting.MatchupRequest) (reporting.MatchupReport, error)
}

func (r *syntheticReports) Catalog(context.Context) (reporting.Catalog, error) {
	return r.catalog, r.err
}

func (r *syntheticReports) Recommendations(_ context.Context, req reporting.RecommendationRequest) (reporting.RecommendationReport, error) {
	return r.rank(req)
}

func (r *syntheticReports) Matchups(_ context.Context, req reporting.MatchupRequest) (reporting.MatchupReport, error) {
	return r.matchups(req)
}

type memoryStore struct {
	*appstore.Store
	series       map[appstore.SeriesID]draft.Series
	plans        []appstore.CoachPlan
	tiers        []appstore.ChampionTier
	applyCalls   int
	lastExpected draft.Revision
	commandErr   error
}

func (s *memoryStore) CreateSeries(_ context.Context, format draft.Format, a, b draft.TeamKey) (appstore.SavedSeries, error) {
	state, err := draft.NewSeries(format, a, b)
	if err != nil {
		return appstore.SavedSeries{}, err
	}
	id := appstore.SeriesID(len(s.series) + 1)
	s.series[id] = state
	return appstore.SavedSeries{ID: id, State: state}, nil
}

func (s *memoryStore) ListSeries(context.Context) ([]appstore.SeriesSummary, error) {
	var out []appstore.SeriesSummary
	for id, series := range s.series {
		teams := series.Teams()
		out = append(out, appstore.SeriesSummary{ID: id, Format: series.Format(), TeamA: teams[0], TeamB: teams[1], Revision: series.Revision()})
	}
	return out, nil
}

func (s *memoryStore) GetSeries(_ context.Context, id appstore.SeriesID) (appstore.SavedSeries, error) {
	state, ok := s.series[id]
	if !ok {
		return appstore.SavedSeries{}, appstore.ErrNotFound
	}
	return appstore.SavedSeries{ID: id, State: state}, nil
}

func (s *memoryStore) ApplyCommand(ctx context.Context, id appstore.SeriesID, rev draft.Revision, command appstore.Command) (appstore.SavedSeries, error) {
	s.applyCalls++
	s.lastExpected = rev
	if s.commandErr != nil {
		return appstore.SavedSeries{}, s.commandErr
	}
	saved, err := s.GetSeries(ctx, id)
	if err != nil {
		return appstore.SavedSeries{}, err
	}
	next, err := command.Apply(saved.State, rev)
	if err != nil {
		return appstore.SavedSeries{}, err
	}
	s.series[id] = next
	return appstore.SavedSeries{ID: id, State: next}, nil
}

func (s *memoryStore) CreatePlan(_ context.Context, id appstore.SeriesID, choices []draft.Action) (appstore.CoachPlan, error) {
	p := appstore.CoachPlan{ID: appstore.PlanID(len(s.plans) + 1), SeriesID: id, Choices: choices}
	s.plans = append(s.plans, p)
	return p, nil
}

func (s *memoryStore) ListPlans(_ context.Context, series appstore.SeriesID) ([]appstore.CoachPlan, error) {
	var out []appstore.CoachPlan
	for _, p := range s.plans {
		if p.SeriesID == series {
			out = append(out, p)
		}
	}
	return out, nil
}

func (s *memoryStore) PlanRevisionsAvailable(context.Context) (bool, error) { return false, nil }

func (s *memoryStore) PutTier(_ context.Context, tier appstore.ChampionTier) error {
	for i, row := range s.tiers {
		if row.Team == tier.Team && row.Role == tier.Role && row.ChampionID == tier.ChampionID {
			s.tiers[i] = tier
			return nil
		}
	}
	s.tiers = append(s.tiers, tier)
	return nil
}

func (s *memoryStore) ListTiers(_ context.Context, team draft.TeamKey, role appstore.Role) ([]appstore.ChampionTier, error) {
	var out []appstore.ChampionTier
	for _, tier := range s.tiers {
		if tier.Team == team && tier.Role == role {
			out = append(out, tier)
		}
	}
	return out, nil
}
