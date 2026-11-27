package reporting_test

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/draftapi"
	"riftconsole/internal/reporting"
)

// Only the revision-scoped read is available to the HTTP handler.
type readOnlySeries struct {
	*appstore.Store
	state draft.Series
}

func (s readOnlySeries) GetSeries(_ context.Context, id appstore.SeriesID) (appstore.SavedSeries, error) {
	return appstore.SavedSeries{ID: id, State: s.state}, nil
}

func TestDraftAPIPhasePicksShareReadsAndRespectRemainingSeats(t *testing.T) {
	s, err := draft.NewSeries(draft.Bo3, "orchard", "quarry")
	advance := func(next draft.Series, err error) {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
		s = next
	}
	if err != nil {
		t.Fatal(err)
	}
	advance(s.StartGame(s.Revision(), "orchard"))
	var priorPick draft.ChampionID = 930
	for turn, ok := s.Next(); ok; turn, ok = s.Next() {
		var id draft.ChampionID
		if turn.Kind == draft.Pick {
			id = priorPick
			priorPick++
		}
		advance(s.Apply(s.Revision(), draft.Action{Side: turn.Side, Kind: turn.Kind, ChampionID: id}))
	}
	advance(s.RecordWinner(s.Revision(), "orchard"))
	advance(s.StartGame(s.Revision(), "orchard"))
	for _, id := range []draft.ChampionID{902, 0, 0, 0, 0, 0, 912, 911, 915, 913, 914, 916, 0, 0, 0, 0, 917} {
		turn, _ := s.Next()
		advance(s.Apply(s.Revision(), draft.Action{Side: turn.Side, Kind: turn.Kind, ChampionID: id}))
	}

	ids := []string{"duo", "other", "third", "counter"}
	legal := []int{903, 904, 906, 907, 908, 909, 999}
	names := [][]any{{903, "Ace"}, {904, "Aide"}, {906, "Zed"}, {907, "Synergyless"}, {908, "Reserved role"}, {909, "Zulu"}, {999, "Unobserved"}}
	catalog := append(slices.Clone(names), []any{902, "Already banned"}, []any{930, "Fearless"})
	reports := service(t,
		result{nil, [][]any{{"orchard", "Orchard", false}, {"quarry", "Quarry", false}}},
		result{args: []any{false}}, result{}, result{nil, catalog},
		result{[]any{false, 2030, "synthetic-stage", "15.8", "", "", "red", true}, [][]any{
			{"duo", "red", "orchard", "quarry"}, {"other", "red", "orchard", "quarry"}, {"third", "red", "orchard", "quarry"}, {"counter", "red", "quarry", "orchard"},
		}},
		result{[]any{ids, []string{"red", "red", "red", "red"}}, [][]any{
			{"duo", "orchard", "red", "pick", 912, "Bot", true},
			{"duo", "orchard", "red", "pick", 904, "Support", true},
			{"duo", "orchard", "red", "pick", 906, "Jungle", true},
			{"duo", "orchard", "red", "pick", 909, "Top", true},
			{"other", "orchard", "red", "pick", 904, "Jungle", true},
			{"other", "orchard", "red", "pick", 908, "Bot", true},
			{"third", "orchard", "red", "pick", 906, "Jungle", true},
			{"third", "orchard", "red", "pick", 907, "Mid", true},
		}},
		result{[]any{legal}, names},
		result{[]any{ids}, [][]any{
			{"counter", "blue", 903, "Mid", true}, {"counter", "red", 911, "Mid", false},
			{"counter", "blue", 912, "Bot", true}, {"counter", "red", 915, "Bot", false},
			{"third", "blue", 911, "Mid", false}, {"third", "red", 907, "Mid", true},
		}},
	)
	path := fmt.Sprintf("/api/v1/draft/series/1/recommendations?revision=%d&boardId=1&assign=912:bot,911:mid,915:bot&role=top&competition=international&season=2030&stage=synthetic-stage&patch=15.8&side=red&last10=true", s.Revision())
	w := httptest.NewRecorder()
	draftapi.New(readOnlySeries{state: s}, reports).ServeHTTP(w, httptest.NewRequest(http.MethodGet, path, nil))
	var out draftapi.RecommendationsResult
	if err := json.Unmarshal(w.Body.Bytes(), &out); err != nil || w.Code != http.StatusOK {
		t.Fatalf("recommendations returned %d: %s (decode %v)", w.Code, w.Body, err)
	}
	if out.Revision != s.Revision() || out.TeamKey != "orchard" || out.Role != "top" || out.Side != "red" ||
		out.Cohort.Games != 4 || len(out.Recommendations) != 1 || out.Recommendations[0].ChampionID != 909 {
		t.Fatalf("selected rank: %+v", out)
	}
	phase := out.PhaseSuggestions
	if phase.Phase != "pick2" || phase.Side != "blue" || phase.Bans == nil || len(phase.Bans) != 0 || len(phase.Picks) != 2 {
		t.Fatalf("expected two remaining seats despite four possible open roles: %+v", phase)
	}
	want := []reporting.SuggestedPick{
		{Role: reporting.Mid, Recommendation: reporting.Recommendation{ChampionID: 903, ChampionName: "Ace", Why: reporting.CounterMatchup,
			Primary: ratio(0, 1), Cohort: ratio(0, 1), Counter: &reporting.Counter{AnchorChampionID: 911, Role: reporting.Mid, Side: reporting.Blue, Wins: ratio(1, 1)}}},
		{Role: reporting.Support, Recommendation: reporting.Recommendation{ChampionID: 904, ChampionName: "Aide", Why: reporting.CohortRolePicks,
			Primary: ratio(1, 1), Cohort: ratio(1, 1), OpenRoleFlex: []reporting.RoleCount{{Role: reporting.Jungle, Games: 1}, {Role: reporting.Support, Games: 1}},
			Synergy: &reporting.Synergy{AnchorChampionID: 912, AnchorRole: reporting.Bot, PartnerRole: reporting.Support, CoPicks: ratio(1, 1), Basis: "cohort"}}},
	}
	if !reflect.DeepEqual(phase.Picks, want) {
		t.Fatalf("phase picks and evidence = %s", w.Body)
	}
	if !slices.Equal(out.Matchups, []reporting.LaneMatchup{{Role: reporting.Bot, BlueChampionID: 912, RedChampionID: 915, BlueWins: ratio(1, 1), RedWins: ratio(0, 1)}}) {
		t.Fatalf("board evidence = %+v", out.Matchups)
	}
}
