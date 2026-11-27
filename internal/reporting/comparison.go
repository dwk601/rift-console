package reporting

import (
	"cmp"
	"slices"
)

type RateDelta struct {
	Current  Frequency `json:"current"`
	Previous Frequency `json:"previous"`
	Change   *float64  `json:"change"`
}

type RolePickDelta struct {
	Role       Role      `json:"role"`
	ChampionID int       `json:"championId"`
	Picks      RateDelta `json:"picks"`
	Wins       RateDelta `json:"wins"`
}

type BanDelta struct {
	ChampionID int       `json:"championId"`
	Bans       RateDelta `json:"bans"`
}

type PatchComparison struct {
	Previous  Cohort          `json:"previous"`
	RolePicks []RolePickDelta `json:"rolePicks"`
	Bans      []BanDelta      `json:"bans"`
}

func rateDelta(current, previous Frequency) RateDelta {
	out := RateDelta{Current: current, Previous: previous}
	if current.Total > 0 && previous.Total > 0 {
		change := float64(current.N)/float64(current.Total) - float64(previous.N)/float64(previous.Total)
		out.Change = &change
	}
	return out
}

func compareDraft(prior Cohort, current, previous draftSummary) *PatchComparison {
	out := &PatchComparison{Previous: prior, RolePicks: []RolePickDelta{}, Bans: []BanDelta{}}
	for _, key := range unionKeys(current.picks, previous.picks) {
		a, b := current.rolePick(key), previous.rolePick(key)
		out.RolePicks = append(out.RolePicks, RolePickDelta{key.role, key.id, rateDelta(a.Picks, b.Picks), rateDelta(a.Wins, b.Wins)})
	}
	slices.SortFunc(out.RolePicks, func(a, b RolePickDelta) int {
		return cmp.Or(cmp.Compare(a.Role, b.Role), cmp.Compare(a.ChampionID, b.ChampionID))
	})
	ids := unionKeys(current.bans, previous.bans)
	slices.Sort(ids)
	for _, id := range ids {
		out.Bans = append(out.Bans, BanDelta{id, rateDelta(current.ban(id), previous.ban(id))})
	}
	return out
}

func unionKeys[K comparable, V any](a, b map[K]V) []K {
	keys := make([]K, 0, len(a)+len(b))
	for k := range a {
		keys = append(keys, k)
	}
	for k := range b {
		if _, exists := a[k]; !exists {
			keys = append(keys, k)
		}
	}
	return keys
}
