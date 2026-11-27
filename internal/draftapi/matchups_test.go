package draftapi_test

import (
	"net/http"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/draftapi"
	"riftconsole/internal/reporting"
)

func TestBoardMatchupsIncludeFinalPickWithoutAnActiveTurn(t *testing.T) {
	a, store, reports := fixture()
	create(t, a)
	b := command(t, a, `{"revision":0,"kind":"start_game","teamKey":"quarry"}`)
	for _, id := range []int{0, 0, 0, 0, 0, 0, 901, 902, 903, 904, 905, 906, 0, 0, 0, 0, 907, 908, 909, 910} {
		b = lock(t, a, b.Revision, b.Turn.Side, b.Turn.Kind, id)
	}
	if b.Turn != nil || !b.CanFinishGame {
		t.Fatalf("final pick did not leave a completed board: %+v", b)
	}
	wantProblem(t, a, http.MethodGet, recPath+"?revision=21", "", 409, "no_active_turn")
	wantProblem(t, a, http.MethodGet, matchupsPath+"?revision=20", "", 409, "stale_revision")
	wantProblem(t, a, http.MethodGet, matchupsPath+"?revision=21&role=mid", "", 400, "invalid_request")
	wantProblem(t, a, http.MethodGet, matchupsPath+"?revision=21&boardId=1&assign=911:mid", "", 400, "invalid_request")

	writes := store.applyCalls
	filters := reporting.Filters{Competition: reporting.International, Season: 2030, Stage: "fixture-stage", Patch: "15.8", Last10: true}
	lane := reporting.LaneMatchup{Role: reporting.Mid, BlueChampionID: 909, RedChampionID: 910,
		BlueWins: reporting.Frequency{N: 1, Total: 3}, RedWins: reporting.Frequency{N: 2, Total: 3}}
	reports.matchups = func(req reporting.MatchupRequest) (reporting.MatchupReport, error) {
		blue := []reporting.LockedPick{{ChampionID: 901}, {ChampionID: 904}, {ChampionID: 905}, {ChampionID: 908}, {ChampionID: 909, AssignedRole: reporting.Mid}}
		red := []reporting.LockedPick{{ChampionID: 902}, {ChampionID: 903}, {ChampionID: 906}, {ChampionID: 907}, {ChampionID: 910, AssignedRole: reporting.Mid}}
		if req.Filters != filters || !slices.Equal(req.BlueLockedPicks, blue) || !slices.Equal(req.RedLockedPicks, red) {
			t.Fatalf("completed-board evidence scope: %+v", req)
		}
		return reporting.MatchupReport{Cohort: reporting.Cohort{Filters: filters, ResolvedStage: filters.Stage, Games: 4}, Matchups: []reporting.LaneMatchup{lane}}, nil
	}
	var out draftapi.MatchupsResult
	w := jsonCall(t, a, http.MethodGet, matchupsPath+"?revision=21&boardId=1&assign=909:mid,910:mid&competition=international&season=2030&stage=fixture-stage&patch=15.8&side=all&last10=true", "", 200, &out)
	if out.Revision != 21 || out.Cohort.Filters != filters || out.Cohort.Games != 4 || !slices.Equal(out.Matchups, []reporting.LaneMatchup{lane}) || w.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("final-pick evidence: %s", w.Body)
	}
	var live boardView
	jsonCall(t, a, http.MethodGet, itemPath, "", 200, &live)
	if writes != store.applyCalls || !reflect.DeepEqual(live, b) {
		t.Fatalf("matchups changed the board: %+v", live)
	}
}
