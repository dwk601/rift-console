package reporting_test

import (
	"errors"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/reporting"
)

func lock(id int, role reporting.Role) reporting.LockedPick {
	return reporting.LockedPick{ChampionID: id, AssignedRole: role}
}

func TestMatchupsCountOnlyUnambiguousSameLaneGamesInTheWindow(t *testing.T) {
	filters := reporting.Filters{Season: 2030, Patch: "15.8", TeamKey: "orchard", Last10: true}
	fixtures := []struct {
		id   string
		rows [][]any
	}{
		{"blue-win", [][]any{{"blue", 101, "ADC", true}, {"blue", 101, "bot", true}, {"red", 102, "Bottom", false}}},
		{"red-win", [][]any{{"blue", 101, "Bot", false}, {"red", 102, "ADC", true}}},
		{"swapped", [][]any{{"blue", 102, "Bot", true}, {"red", 101, "ADC", false}}},
		{"off-role", [][]any{{"blue", 101, "Mid", true}, {"red", 102, "Mid", false}}},
		{"missing-result", [][]any{{"blue", 101, "Bot", nil}, {"red", 102, "ADC", nil}}},
		{"conflicting-result", [][]any{{"blue", 101, "Bot", true}, {"red", 102, "ADC", true}}},
		{"duplicate-lane", [][]any{{"blue", 101, "Bot", true}, {"red", 102, "ADC", false}, {"red", 107, "Bot", false}}},
		{"missing-opponent", [][]any{{"blue", 101, "Bot", true}, {"red", nil, "Bot", false}}},
		{"other-mid", [][]any{{"blue", 103, "Mid", true}, {"red", 104, "Mid", false}}},
		{"other-mid-top", [][]any{{"blue", 103, "Top", true}, {"red", 106, "Top", false}}},
	}
	var ids []string
	var games, facts [][]any
	for _, f := range fixtures {
		ids = append(ids, f.id)
		games = append(games, []any{f.id, "blue", "orchard", "quarry"})
		for _, row := range f.rows {
			facts = append(facts, append([]any{f.id}, row...))
		}
	}
	games = append(games, []any{"blue-win", "red", "quarry", "orchard"})
	cohort := result{[]any{true, 2030, "", "15.8", "orchard", "", "", true}, games}
	history := result{[]any{ids}, facts}
	bot := reporting.LaneMatchup{Role: reporting.Bot, BlueChampionID: 101, RedChampionID: 102, BlueWins: ratio(1, 2), RedWins: ratio(1, 2)}
	mid := reporting.LaneMatchup{Role: reporting.Mid, BlueChampionID: 103, RedChampionID: 104, BlueWins: ratio(1, 1), RedWins: ratio(0, 1)}
	for _, tc := range []struct {
		name string
		blue []reporting.LockedPick
		want []reporting.LaneMatchup
	}{
		{"assignments override observed flex", []reporting.LockedPick{lock(101, reporting.Bot), lock(103, reporting.Mid)}, []reporting.LaneMatchup{mid, bot}},
		{"unresolved flex has no board evidence", []reporting.LockedPick{lock(101, reporting.Bot), lock(103, "")}, []reporting.LaneMatchup{bot}},
		{"inferred solo lane and flex forced by occupied role", []reporting.LockedPick{lock(101, reporting.Bot), lock(103, ""), lock(105, reporting.Top)}, []reporting.LaneMatchup{mid, bot}},
		{"coach role with no evidence is omitted", []reporting.LockedPick{lock(101, reporting.Support)}, []reporting.LaneMatchup{}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := service(t, cohort, history)
			out, err := s.Matchups(t.Context(), reporting.MatchupRequest{Filters: filters, BlueLockedPicks: tc.blue,
				RedLockedPicks: []reporting.LockedPick{lock(102, reporting.Bot), lock(104, ""), lock(106, "")}})
			if err != nil || out.Cohort.Games != len(ids) || !reflect.DeepEqual(out.Matchups, tc.want) {
				t.Fatalf("matchups = %+v, want %v and %d games; error %v", out, tc.want, len(ids), err)
			}
		})
	}
}

func TestRecommendationsRankLaneCountersForPicksAndBans(t *testing.T) {
	games := [][]any{{"solo", "red", "quarry", "orchard"}, {"tie-win", "red", "quarry", "orchard"},
		{"tie-loss", "red", "quarry", "orchard"}, {"wrong-side", "red", "quarry", "orchard"}, {"other-role", "red", "quarry", "orchard"},
		{"board", "red", "quarry", "orchard"}}
	ids := []string{"solo", "tie-win", "tie-loss", "wrong-side", "other-role", "board"}
	sides := []string{"red", "red", "red", "red", "red", "red"}
	facts := [][]any{
		{"solo", "quarry", "red", "pick", 202, "Mid", true},
		{"tie-win", "quarry", "red", "pick", 203, "Mid", true}, {"tie-loss", "quarry", "red", "pick", 203, "Mid", false},
		{"wrong-side", "quarry", "red", "pick", 201, "Mid", false}, {"other-role", "quarry", "red", "pick", 204, "Top", true},
		{"board", "quarry", "red", "pick", 208, "Bot", true},
	}
	laneFacts := [][]any{
		{"solo", "blue", 201, "Mid", false}, {"solo", "red", 202, "Mid", true},
		{"tie-win", "blue", 201, "Mid", false}, {"tie-win", "red", 203, "Mid", true},
		{"tie-loss", "blue", 201, "Mid", true}, {"tie-loss", "red", 203, "Mid", false},
		{"wrong-side", "blue", 204, "Mid", true}, {"wrong-side", "red", 201, "Mid", false},
		{"other-role", "blue", 201, "Top", false}, {"other-role", "red", 204, "Top", true},
		{"board", "blue", 207, "Bot", false}, {"board", "red", 208, "Bot", true},
	}
	for _, tc := range []struct {
		name          string
		action        reporting.Action
		side          reporting.Side
		role          reporting.Role
		want          []int
		wantCounter   bool
		wantLegacyWhy reporting.RankingBasis
	}{
		{"red pick vs blue lock", reporting.Pick, reporting.Red, reporting.Mid, []int{202, 203}, true, reporting.CohortRolePicks},
		{"blue ban vs blue lock", reporting.Ban, reporting.Blue, "", []int{202, 203, 204}, true, reporting.OpponentPicks},
		{"no counter on unrelated lane", reporting.Pick, reporting.Red, reporting.Top, []int{204}, false, reporting.CohortRolePicks},
	} {
		t.Run(tc.name, func(t *testing.T) {
			req := reporting.RecommendationRequest{
				Action: tc.action, Side: tc.side, Role: tc.role, TeamKey: "quarry", OpponentKey: "orchard",
				Filters: reporting.Filters{Season: 2030, Side: reporting.Red}, EligibleChampionIDs: []int{202, 203, 204, 205},
				LockedPicks:         []reporting.LockedPick{lock(208, reporting.Bot)},
				OpposingLockedPicks: []reporting.LockedPick{lock(201, reporting.Mid), lock(207, reporting.Bot)},
			}
			if tc.action == reporting.Ban {
				req.TeamKey, req.OpponentKey = req.OpponentKey, req.TeamKey
				req.RemainingPhaseBans = 1
			}
			s := service(t, result{[]any{true, 2030, "", "", "", "", "red", false}, games},
				result{[]any{ids, sides}, facts}, result{[]any{req.EligibleChampionIDs}, [][]any{{202, "Zed"}, {203, "Ace"}, {204, "Bard"}, {205, "No data"}}},
				result{[]any{ids}, laneFacts})
			out, err := s.Recommendations(t.Context(), req)
			if err != nil || !slices.Equal(rankedIDs(out), tc.want) {
				t.Fatalf("ranked %v, want %v; error %v", rankedIDs(out), tc.want, err)
			}
			if want := []reporting.LaneMatchup{{Role: reporting.Bot, BlueChampionID: 207, RedChampionID: 208, BlueWins: ratio(0, 1), RedWins: ratio(1, 1)}}; !slices.Equal(out.Matchups, want) {
				t.Fatalf("board = %+v, want %+v", out.Matchups, want)
			}
			if tc.action == reporting.Ban && !reflect.DeepEqual(out.PhaseBans, out.Recommendations[:1]) {
				t.Fatalf("expected a single phase ban with the full counter evidence: %+v", out.PhaseBans)
			}
			for _, rec := range out.Recommendations {
				if tc.wantCounter && rec.ChampionID == 202 {
					want := &reporting.Counter{AnchorChampionID: 201, Role: reporting.Mid, Side: reporting.Red, Wins: ratio(1, 1)}
					if rec.Why != reporting.CounterMatchup || !reflect.DeepEqual(rec.Counter, want) {
						t.Fatalf("marked counter = %+v, want %+v with reason %s", rec.Counter, want, reporting.CounterMatchup)
					}
				} else if rec.Counter != nil || rec.Why != tc.wantLegacyWhy {
					t.Fatalf("ordinary recommendation = %+v, want %s without counter", rec, tc.wantLegacyWhy)
				}
			}
		})
	}
}

func TestCountersUseRoleFitOpenLanes(t *testing.T) {
	games := [][]any{{"g1", "blue", "quarry", "orchard"}, {"g2", "blue", "quarry", "orchard"}, {"g3", "blue", "quarry", "orchard"}}
	ids, sides := []string{"g1", "g2", "g3"}, []string{"blue", "blue", "blue"}
	facts := [][]any{{"g1", "quarry", "blue", "pick", 301, "Mid", true}}
	laneFacts := [][]any{
		{"g1", "blue", 301, "Mid", true}, {"g1", "red", 401, "Mid", false},
		{"g2", "red", 301, "Top", true}, {"g2", "blue", 303, "Top", false},
		{"g3", "blue", 302, "Mid", true}, {"g3", "red", 401, "Mid", false},
	}
	for _, tc := range []struct {
		name   string
		locks  []reporting.LockedPick
		filled []reporting.Role
		want   []int
	}{
		{"lock seen only in Mid by the side facts leaves Mid filled", []reporting.LockedPick{{ChampionID: 301}}, []reporting.Role{reporting.Mid}, nil},
		{"without that lock Mid stays open for the counter", nil, nil, []int{302}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := service(t, result{[]any{true, 2030, "", "", "", "", "blue", false}, games},
				result{[]any{ids, sides}, facts}, result{[]any{[]int{302}}, [][]any{{302, "Counter"}}},
				result{[]any{ids}, laneFacts})
			out, err := s.Recommendations(t.Context(), reporting.RecommendationRequest{
				Action: reporting.Pick, Role: reporting.Mid, Side: reporting.Blue, TeamKey: "quarry", OpponentKey: "orchard",
				Filters: reporting.Filters{Season: 2030, Side: reporting.Blue}, EligibleChampionIDs: []int{302},
				LockedPicks: tc.locks, OpposingLockedPicks: []reporting.LockedPick{lock(401, reporting.Mid)},
			})
			var filled []reporting.Role
			if out.RoleFit != nil {
				filled = out.RoleFit.DefinitelyFilled
			}
			if err != nil || !slices.Equal(rankedIDs(out), tc.want) || !slices.Equal(filled, tc.filled) {
				t.Fatalf("ranked %v, definitely filled %v; want %v and %v; error %v", rankedIDs(out), filled, tc.want, tc.filled, err)
			}
		})
	}
}

func TestMatchupRequestsRejectConflictingBoardLocks(t *testing.T) {
	s := service(t)
	if _, err := s.Matchups(t.Context(), reporting.MatchupRequest{
		BlueLockedPicks: []reporting.LockedPick{lock(101, reporting.Bot)}, RedLockedPicks: []reporting.LockedPick{lock(101, reporting.Support)},
	}); !errors.Is(err, reporting.ErrInvalidFilter) {
		t.Fatalf("same champion on both sides returned %v", err)
	}
}
