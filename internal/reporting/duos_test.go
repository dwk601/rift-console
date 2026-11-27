package reporting_test

import (
	"fmt"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/reporting"
)

type practicePick struct {
	id   int
	role string
}

type practiceHistory struct {
	games, facts [][]any
	ids, sides   []string
}

func (h *practiceHistory) lineup(game int, side, team string, picks ...practicePick) {
	id := fmt.Sprintf("practice-%d", game)
	h.ids, h.sides = append(h.ids, id), append(h.sides, side)
	h.games = append(h.games, []any{id, side, team, "practice-opponent"})
	for _, p := range picks {
		h.facts = append(h.facts, []any{id, team, side, "pick", p.id, p.role, false})
	}
}

func (h practiceHistory) report(t *testing.T, req reporting.RecommendationRequest, names ...[]any) reporting.RecommendationReport {
	t.Helper()
	req.Filters.Season = 2030
	s := service(t, result{[]any{true, 2030, "", "", "", "", string(req.Filters.Side), false}, h.games},
		result{[]any{h.ids, h.sides}, h.facts}, result{[]any{req.EligibleChampionIDs}, names})
	out, err := s.Recommendations(t.Context(), req)
	if err != nil {
		t.Fatal(err)
	}
	return out
}

func rankedIDs(report reporting.RecommendationReport) []int {
	ids := make([]int, 0, len(report.Recommendations))
	for _, rec := range report.Recommendations {
		ids = append(ids, rec.ChampionID)
	}
	return ids
}

func TestRedBanUsesBlueLockedLanesAndDisruptsOpenMidPairs(t *testing.T) {
	var h practiceHistory
	for i := 1; i <= 5; i++ {
		h.lineup(i, "blue", "orchard", practicePick{1, "ADC"}, practicePick{2, "Support"},
			practicePick{3, "Mid"}, practicePick{6, "Jungle"}, practicePick{7, "Top"})
		if i <= 3 {
			h.lineup(10+i, "blue", "orchard", practicePick{4, "Bot"}, practicePick{5, "Sup"},
				practicePick{8, "Mid"}, practicePick{9, "Jungle"})
		}
	}
	for _, tc := range []struct {
		name   string
		locks  []reporting.LockedPick
		filled []reporting.Role
		ids    []int
	}{
		{"ADC and Support with unknown third lock", []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 2}, {ChampionID: 11}},
			[]reporting.Role{reporting.Bot, reporting.Support}, []int{6, 7, 8, 9}},
		{"ADC, Support and Mid", []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 2}, {ChampionID: 3}},
			[]reporting.Role{reporting.Mid, reporting.Bot, reporting.Support}, []int{6, 7, 9}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := h.report(t, reporting.RecommendationRequest{Action: reporting.Ban, TeamKey: "quarry", OpponentKey: "orchard",
				Filters: reporting.Filters{Side: reporting.Blue}, LockedPicks: tc.locks,
				EligibleChampionIDs: []int{4, 5, 6, 7, 8, 9, 10}},
				[]any{4, "Alternate ADC"}, []any{5, "Alternate Support"}, []any{6, "Jungler"}, []any{7, "Top laner"},
				[]any{8, "Other mid"}, []any{9, "Spare jungle"}, []any{10, "Unseen"})
			if got := rankedIDs(out); !slices.Equal(got, tc.ids) || out.RoleFit == nil || !slices.Equal(out.RoleFit.DefinitelyFilled, tc.filled) || out.RoleFit.Basis != "observed" {
				t.Fatalf("recommendations %v, role fit %+v; want %v and observed %v", got, out.RoleFit, tc.ids, tc.filled)
			}
			if slices.Contains(tc.filled, reporting.Mid) {
				for i, partner := range []reporting.Role{reporting.Jungle, reporting.Top} {
					want := &reporting.Synergy{AnchorChampionID: 3, AnchorRole: reporting.Mid, PartnerRole: partner, CoPicks: ratio(5, 5), Basis: "team"}
					if got := out.Recommendations[i].Synergy; !reflect.DeepEqual(got, want) {
						t.Fatalf("pair = %+v, want %+v", got, want)
					}
				}
			} else if out.Recommendations[0].Synergy != nil {
				t.Fatal("highlighted a partner for a closed duo")
			}
		})
	}
}

func TestObservedDuoDirectionsForPicksAndBans(t *testing.T) {
	for _, roles := range [][2]reporting.Role{
		{reporting.Bot, reporting.Support}, {reporting.Support, reporting.Bot},
		{reporting.Mid, reporting.Jungle}, {reporting.Jungle, reporting.Mid},
		{reporting.Mid, reporting.Top}, {reporting.Top, reporting.Mid},
	} {
		for _, action := range []reporting.Action{reporting.Pick, reporting.Ban} {
			t.Run(fmt.Sprintf("%s/%s-%s", action, roles[0], roles[1]), func(t *testing.T) {
				var h practiceHistory
				for i := 1; i <= 4; i++ {
					partner := 3
					if i == 1 {
						partner = 2
					}
					h.lineup(i, "blue", "orchard", practicePick{1, string(roles[0])}, practicePick{partner, string(roles[1])})
				}
				// Neither the mirrored side nor an off-role appearance can inflate this pair.
				h.lineup(2, "red", "quarry", practicePick{2, string(roles[1])})
				h.lineup(5, "blue", "orchard", practicePick{1, "unknown"}, practicePick{2, string(roles[1])})
				h.lineup(6, "blue", "cedar", practicePick{1, string(roles[0])}, practicePick{2, string(roles[1])})
				offRole := "Top"
				if roles[0] == reporting.Top || roles[1] == reporting.Top {
					offRole = "Support"
				}
				h.lineup(7, "blue", "cedar", practicePick{1, string(roles[0])}, practicePick{2, offRole})
				req := reporting.RecommendationRequest{Action: action, LockedPicks: []reporting.LockedPick{{ChampionID: 1}}, EligibleChampionIDs: []int{2, 3, 4}}
				if action == reporting.Pick {
					req.TeamKey = "orchard"
				} else {
					req.OpponentKey = "orchard"
				}
				out := h.report(t, req, []any{2, "Ace"}, []any{3, "Zed"}, []any{4, "Unseen"})
				if got := rankedIDs(out); !slices.Equal(got, []int{3, 2}) {
					t.Fatalf("ranked candidates = %v, want [3 2]", got)
				}
				want := &reporting.Synergy{AnchorChampionID: 1, AnchorRole: roles[0], PartnerRole: roles[1], CoPicks: ratio(2, 6), Basis: "cohort"}
				if got := out.Recommendations[1].Synergy; !reflect.DeepEqual(got, want) {
					t.Fatalf("pair = %+v, want %+v", got, want)
				}
			})
		}
	}
}

func TestRoleFitUsesJointFlexAssignmentsAndCoachOverrides(t *testing.T) {
	var h practiceHistory
	for i := 1; i <= 5; i++ {
		flexLane, partner, partnerLane := "Top", 5, "Mid"
		if i > 3 {
			flexLane, partner, partnerLane = "Mid", 6, "Top"
		}
		h.lineup(i, "blue", "orchard", practicePick{1, flexLane}, practicePick{partner, partnerLane}, practicePick{7, "Support"})
		h.lineup(i+10, "blue", "orchard", practicePick{2, "Top"}, practicePick{4, "Jungle"})
		// A flex candidate has Support and Jungle evidence across different games.
		h.lineup(i+20, "blue", "orchard", practicePick{7, "Jungle"})
	}
	for _, tc := range []struct {
		name   string
		locks  []reporting.LockedPick
		filled []reporting.Role
		ids    []int
		basis  string
	}{
		{"one flex and one unknown", []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 3}}, nil, []int{5, 6, 7, 4}, "observed"},
		{"flex is forced Mid by mono Top", []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 2}, {ChampionID: 3}},
			[]reporting.Role{reporting.Top, reporting.Mid}, []int{7, 4}, "observed"},
		{"coach puts flex on Jungle, unknown on Support", []reporting.LockedPick{{ChampionID: 1, AssignedRole: reporting.Jungle}, {ChampionID: 2}, {ChampionID: 3, AssignedRole: reporting.Support}},
			[]reporting.Role{reporting.Top, reporting.Jungle, reporting.Support}, []int{5}, "coach_and_observed"},
		{"coach forces Support, leaving Jungle for candidate flex", []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 2}, {ChampionID: 3, AssignedRole: reporting.Support}},
			[]reporting.Role{reporting.Top, reporting.Mid, reporting.Support}, []int{7, 4}, "coach_and_observed"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := h.report(t, reporting.RecommendationRequest{Action: reporting.Pick, TeamKey: "orchard", LockedPicks: tc.locks,
				EligibleChampionIDs: []int{4, 5, 6, 7}}, []any{4, "Jungle"}, []any{5, "Mid"}, []any{6, "Top"}, []any{7, "Flex"})
			if got := rankedIDs(out); !slices.Equal(got, tc.ids) || out.RoleFit == nil || !slices.Equal(out.RoleFit.DefinitelyFilled, tc.filled) || out.RoleFit.Basis != tc.basis {
				t.Fatalf("recommendations %v, role fit %+v; want %v and %s %v", got, out.RoleFit, tc.ids, tc.basis, tc.filled)
			}
			if len(tc.filled) == 3 && tc.ids[0] == 7 {
				if got := out.Recommendations[0].OpenRoleFlex; !slices.Equal(got, []reporting.RoleCount{{Role: reporting.Jungle, Games: 5}}) {
					t.Fatalf("open flex = %+v, want 5 Jungle games only", got)
				}
			}
		})
	}
}

func TestDuoRankingOrdersByRateCountFrequencyThenName(t *testing.T) {
	var h practiceHistory
	for i := 1; i <= 8; i++ {
		picks := []practicePick{{1, "Mid"}}
		if i <= 4 {
			picks = append(picks, practicePick{3, "Jungle"}) // 4/8
		} else {
			picks = append(picks, practicePick{4, "Jungle"}) // 4/8, higher frequency below
		}
		if i <= 3 {
			picks = append(picks, practicePick{5, "Top"}) // 3/8
		} else if i <= 6 {
			picks = append(picks, practicePick{6, "Top"}) // 3/8, equal frequency, earlier name
		}
		h.lineup(i, "blue", "orchard", picks...)
	}
	for i := 1; i <= 4; i++ {
		picks := []practicePick{{2, "Bot"}}
		if i <= 2 {
			picks = append(picks, practicePick{7, "Support"}) // 2/4, lower count
		}
		h.lineup(i+10, "blue", "orchard", picks...)
	}
	h.lineup(15, "blue", "orchard", practicePick{4, "Jungle"})
	out := h.report(t, reporting.RecommendationRequest{Action: reporting.Pick, TeamKey: "orchard",
		LockedPicks: []reporting.LockedPick{{ChampionID: 1}, {ChampionID: 2}}, EligibleChampionIDs: []int{3, 4, 5, 6, 7}},
		[]any{3, "Alfa"}, []any{4, "Zulu"}, []any{5, "Yankee"}, []any{6, "Bravo"}, []any{7, "Aardvark"})
	if got := rankedIDs(out); !slices.Equal(got, []int{4, 3, 7, 6, 5}) {
		t.Fatalf("ranked IDs = %v, want [4 3 7 6 5]", got)
	}
}
