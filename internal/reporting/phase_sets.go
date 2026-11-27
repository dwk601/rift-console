package reporting

import (
	"cmp"
	"slices"
)

type SuggestedPick struct {
	Role Role `json:"role"`
	Recommendation
}

// SuggestPickSet fills as many open lanes as remaining seats and evidence allow, then prefers
// more first choices, more second choices, and so on. Tied rank profiles compare names in rank
// order. Only distinct, observed, legal candidates count toward ranks. placements lists the lanes
// of each maximum placement of the locked picks, with one empty list when none is placed. A set
// is valid only if some maximum placement leaves all of its lanes free, so a suggestion never
// costs a lock a placeable lane. Results are in lane order.
func SuggestPickSet(ranked map[Role][]Recommendation, placements [][]Role, legalIDs []int, remainingSeats int) []SuggestedPick {
	legal := phaseLegalIDs(legalIDs)
	limit := min(len(lanes), remainingSeats)
	if limit <= 0 {
		return []SuggestedPick{}
	}
	occupied := make([]laneMask, 0, len(placements))
	for _, roles := range placements {
		occupied = append(occupied, laneSetOf(roles))
	}
	keeps := func(taken laneMask) bool {
		return slices.ContainsFunc(occupied, func(lanesUsed laneMask) bool { return lanesUsed&taken == 0 })
	}
	var choices [len(lanes)][]Recommendation
	for lane, role := range lanes {
		// At most limit-1 other picks can block this lane's top limit.
		choices[lane] = phaseCandidates(ranked[role], legal, limit)
	}

	var best phasePickSet
	used := make(map[int]bool)
	var search func(int, laneMask, phasePickSet)
	search = func(lane int, taken laneMask, set phasePickSet) {
		if lane == len(lanes) || set.size == limit {
			if set.betterThan(best) {
				best = set
			}
			return
		}
		for rank, rec := range choices[lane] {
			id := rec.ChampionID
			if next := taken | laneBit(lane); !used[id] && keeps(next) {
				used[id] = true
				search(lane+1, next, set.with(rankedPhasePick{rec, rank, lane}))
				delete(used, id)
			}
		}
		search(lane+1, taken, set)
	}
	search(0, 0, phasePickSet{})
	picks := best.picks[:best.size]
	slices.SortFunc(picks, func(a, b rankedPhasePick) int { return cmp.Compare(a.lane, b.lane) })
	out := make([]SuggestedPick, 0, best.size)
	for _, pick := range picks {
		out = append(out, SuggestedPick{lanes[pick.lane], clonePhaseRecommendation(pick.rec)})
	}
	return out
}

// SuggestBanSet takes the best distinct legal candidates with evidence. The limit
// is the requesting side's remaining ban steps in this phase, not both sides' steps.
func SuggestBanSet(ranked []Recommendation, legalIDs []int, remainingOwnSteps int) []Recommendation {
	out := phaseCandidates(ranked, phaseLegalIDs(legalIDs), remainingOwnSteps)
	for i, rec := range out {
		out[i] = clonePhaseRecommendation(rec)
	}
	return out
}

func phaseLegalIDs(ids []int) map[int]bool {
	legal := make(map[int]bool, len(ids))
	for _, id := range ids {
		if id > 0 {
			legal[id] = true
		}
	}
	return legal
}

func phaseCandidates(ranked []Recommendation, legal map[int]bool, limit int) []Recommendation {
	out := make([]Recommendation, 0, min(len(ranked), max(0, limit)))
	seen := make(map[int]bool)
	for _, rec := range ranked {
		if len(out) >= limit {
			break
		}
		if id := rec.ChampionID; legal[id] && !seen[id] && hasPhaseEvidence(rec) {
			seen[id] = true
			out = append(out, rec)
		}
	}
	return out
}

func hasPhaseEvidence(rec Recommendation) bool {
	return rec.Primary.N > 0 || rec.Cohort.N > 0 || (rec.Synergy != nil && rec.Synergy.CoPicks.N > 0) ||
		(rec.Counter != nil && rec.Counter.Wins.N > 0)
}

func clonePhaseRecommendation(rec Recommendation) Recommendation {
	rec.OpenRoleFlex = slices.Clone(rec.OpenRoleFlex)
	if rec.Synergy != nil {
		synergy := *rec.Synergy
		rec.Synergy = &synergy
	}
	if rec.Counter != nil {
		counter := *rec.Counter
		rec.Counter = &counter
	}
	return rec
}

type rankedPhasePick struct {
	rec        Recommendation
	rank, lane int
}

func comparePhasePicks(a, b rankedPhasePick) int {
	return cmp.Or(cmp.Compare(a.rank, b.rank), displayOrder(a.rec.ChampionName, b.rec.ChampionName),
		cmp.Compare(a.rec.ChampionID, b.rec.ChampionID), cmp.Compare(a.lane, b.lane))
}

type phasePickSet struct {
	picks [len(lanes)]rankedPhasePick
	size  int
}

func (s phasePickSet) with(pick rankedPhasePick) phasePickSet {
	i := s.size
	for i > 0 && comparePhasePicks(pick, s.picks[i-1]) < 0 {
		s.picks[i] = s.picks[i-1]
		i--
	}
	s.picks[i] = pick
	s.size++
	return s
}

func (s phasePickSet) betterThan(other phasePickSet) bool {
	if s.size != other.size {
		return s.size > other.size
	}
	for i := range s.size {
		if a, b := s.picks[i].rank, other.picks[i].rank; a != b {
			return a < b
		}
	}
	for i := range s.size {
		if order := displayOrder(s.picks[i].rec.ChampionName, other.picks[i].rec.ChampionName); order != 0 {
			return order < 0
		}
	}
	return slices.CompareFunc(s.picks[:s.size], other.picks[:other.size], comparePhasePicks) < 0
}
