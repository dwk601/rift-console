package reporting_test

import (
	"fmt"
	"reflect"
	"slices"
	"testing"

	"riftconsole/internal/reporting"
)

func TestSuggestPickSetMatchesBeforeBreakingTies(t *testing.T) {
	flex := phasePick(901, "Flex")
	zulu := phasePick(902, "Zulu")
	alpha := phasePick(903, "alpha")
	unique := phasePick(904, "Unique")
	for _, tc := range []struct {
		name        string
		top, jungle []reporting.Recommendation
		want        []reporting.SuggestedPick
	}{
		{"fill both lanes even when a duplicate precedes the alternative", []reporting.Recommendation{flex, flex, zulu}, []reporting.Recommendation{flex},
			[]reporting.SuggestedPick{{Role: reporting.Top, Recommendation: zulu}, {Role: reporting.Jungle, Recommendation: flex}}},
		{"first choices outrank alphabetical alternatives", []reporting.Recommendation{zulu, alpha}, []reporting.Recommendation{unique},
			[]reporting.SuggestedPick{{Role: reporting.Top, Recommendation: zulu}, {Role: reporting.Jungle, Recommendation: unique}}},
		{"alphabetical order breaks equal rank profiles", []reporting.Recommendation{flex, alpha}, []reporting.Recommendation{flex, zulu},
			[]reporting.SuggestedPick{{Role: reporting.Top, Recommendation: alpha}, {Role: reporting.Jungle, Recommendation: flex}}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			got := reporting.SuggestPickSet(map[reporting.Role][]reporting.Recommendation{reporting.Top: tc.top, reporting.Jungle: tc.jungle},
				[][]reporting.Role{nil}, []int{901, 902, 903, 904}, 2)
			if !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("picks = %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestSuggestPickSetRequiresOpenLegalObservedLanes(t *testing.T) {
	midEvidence := func() reporting.Recommendation {
		return reporting.Recommendation{
			ChampionID: 912, ChampionName: "Pair", Why: reporting.CohortRolePicks,
			Primary: reporting.Frequency{Total: 4}, Cohort: reporting.Frequency{Total: 9},
			Synergy: &reporting.Synergy{AnchorChampionID: 919, AnchorRole: reporting.Top, PartnerRole: reporting.Mid,
				CoPicks: reporting.Frequency{N: 2, Total: 3}, Basis: "cohort"},
			OpenRoleFlex: []reporting.RoleCount{{Role: reporting.Mid, Games: 3}, {Role: reporting.Jungle, Games: 1}},
		}
	}
	// 910 is current-game banned; 911 is unavailable due to hard fearless.
	mid := []reporting.Recommendation{phasePick(910, "Banned"), phasePick(911, "Fearless"), midEvidence()}
	legal := []int{915, 914, 913, 912, 916}
	placements := [][]reporting.Role{{reporting.Top, reporting.Bot}}
	got := reporting.SuggestPickSet(map[reporting.Role][]reporting.Recommendation{
		reporting.Top:    {phasePick(913, "Locked")},
		reporting.Bot:    {phasePick(914, "Also locked")},
		reporting.Mid:    mid,
		reporting.Jungle: {{ChampionID: 915, ChampionName: "Unobserved", Cohort: reporting.Frequency{Total: 4}, Synergy: &reporting.Synergy{}}},
		"":               {phasePick(916, "Unassigned")}, "hidden": {phasePick(916, "Hidden")},
	}, placements, legal, 3)
	want := []reporting.SuggestedPick{{Role: reporting.Mid, Recommendation: midEvidence()}}
	if !reflect.DeepEqual(got, want) {
		t.Fatalf("picks = %+v, want %+v", got, want)
	}
	got[0].OpenRoleFlex[0].Games = 50
	got[0].Synergy.CoPicks.N = 50
	if !reflect.DeepEqual(mid, []reporting.Recommendation{phasePick(910, "Banned"), phasePick(911, "Fearless"), midEvidence()}) ||
		!slices.Equal(legal, []int{915, 914, 913, 912, 916}) || !reflect.DeepEqual(placements, [][]reporting.Role{{reporting.Top, reporting.Bot}}) {
		t.Fatal("suggestions changed their inputs")
	}
}

func TestSuggestBanSetUsesOwnPhaseBudgetAndFirstEvidencePerLegalID(t *testing.T) {
	first := reporting.Recommendation{ChampionID: 921, ChampionName: "Zulu", Why: reporting.OpponentPicks,
		Primary: reporting.Frequency{N: 3, Total: 7}, Cohort: reporting.Frequency{N: 1, Total: 11}}
	second := reporting.Recommendation{ChampionID: 922, ChampionName: "Alpha", Why: reporting.CohortBans,
		Primary: reporting.Frequency{Total: 3}, Cohort: reporting.Frequency{N: 4, Total: 11}}
	third := reporting.Recommendation{ChampionID: 923, ChampionName: "Beta", Why: reporting.CohortBans,
		Cohort: reporting.Frequency{N: 1, Total: 11}}
	ranked := []reporting.Recommendation{
		phasePick(920, "Unavailable"), {ChampionID: 921}, first, phasePick(921, "Duplicate"),
		{ChampionID: 924}, second, third, phasePick(0, "Skipped ban"),
	}
	legal := []int{0, 922, 923, 924, 921, 921}
	for _, tc := range []struct {
		name  string
		steps int
		legal []int
		want  []reporting.Recommendation
	}{
		{"own steps only", 2, legal, []reporting.Recommendation{first, second}},
		{"short evidence list", 4, legal, []reporting.Recommendation{first, second, third}},
		{"no steps", 0, legal, []reporting.Recommendation{}},
		{"no legal ids", 2, nil, []reporting.Recommendation{}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			if got := reporting.SuggestBanSet(ranked, tc.legal, tc.steps); !reflect.DeepEqual(got, tc.want) {
				t.Fatalf("bans = %+v, want %+v", got, tc.want)
			}
		})
	}
}

func TestPhasePicksKeepEveryPlaceableLockPlaceable(t *testing.T) {
	var h practiceHistory
	h.lineup(1, "blue", "quarry", practicePick{601, "Top"})
	h.lineup(2, "blue", "quarry", practicePick{601, "Mid"})
	h.lineup(3, "blue", "quarry", practicePick{602, "Top"})
	h.lineup(4, "blue", "quarry", practicePick{602, "Jungle"})
	h.lineup(5, "blue", "quarry", practicePick{603, "Bot"})
	h.lineup(6, "blue", "quarry", practicePick{701, "Top"})
	h.lineup(7, "blue", "quarry", practicePick{702, "Mid"})
	h.lineup(8, "blue", "quarry", practicePick{703, "Jungle"})
	h.lineup(9, "blue", "quarry", practicePick{704, "Support"})
	for _, tc := range []struct {
		name  string
		locks []reporting.LockedPick
		want  []string
	}{
		{"observed Top/Mid and Top/Jungle locks rule out a Top and Mid suggestion pair", []reporting.LockedPick{{ChampionID: 601}, {ChampionID: 602}, {ChampionID: 603}},
			[]string{"top:701", "support:704"}},
		{"coach Jungle on the Top/Jungle lock keeps the Top/Mid lock on Top or Mid", []reporting.LockedPick{{ChampionID: 601}, {ChampionID: 602, AssignedRole: reporting.Jungle}, {ChampionID: 603}},
			[]string{"top:701", "support:704"}},
		{"coach Top on the Top/Mid lock forces the Top/Jungle lock to Jungle", []reporting.LockedPick{{ChampionID: 601, AssignedRole: reporting.Top}, {ChampionID: 602}, {ChampionID: 603}},
			[]string{"mid:702", "support:704"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			out := h.report(t, reporting.RecommendationRequest{Action: reporting.Pick, TeamKey: "quarry", LockedPicks: tc.locks,
				EligibleChampionIDs: []int{701, 702, 703, 704}, IncludePhasePicks: true},
				[]any{701, "Alpha"}, []any{702, "Bravo"}, []any{703, "Charlie"}, []any{704, "Delta"})
			if got := phaseRoleIDs(out.PhasePicks); !slices.Equal(got, tc.want) {
				t.Fatalf("phase picks %v, want %v", got, tc.want)
			}
		})
	}
}

func phaseRoleIDs(picks []reporting.SuggestedPick) []string {
	out := make([]string, 0, len(picks))
	for _, pick := range picks {
		out = append(out, fmt.Sprintf("%s:%d", pick.Role, pick.ChampionID))
	}
	return out
}

func phasePick(id int, name string) reporting.Recommendation {
	return reporting.Recommendation{ChampionID: id, ChampionName: name, Cohort: reporting.Frequency{N: 1, Total: 8}, Why: reporting.CohortRolePicks}
}
