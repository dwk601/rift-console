package reporting

import (
	"cmp"
	"math/bits"
)

type LockedPick struct {
	ChampionID   int
	AssignedRole Role
}

type RoleCount struct {
	Role  Role `json:"role"`
	Games int  `json:"games"`
}

type RoleFit struct {
	DefinitelyFilled []Role `json:"definitelyFilled"`
	Basis            string `json:"basis"`
}

type Synergy struct {
	AnchorChampionID int       `json:"anchorChampionId"`
	AnchorRole       Role      `json:"anchorRole"`
	PartnerRole      Role      `json:"partnerRole"`
	CoPicks          Frequency `json:"coPicks"`
	Basis            string    `json:"basis"`
}

const (
	topLane = iota
	jungleLane
	midLane
	botLane
	supportLane
)

var lanes = [...]Role{topLane: Top, jungleLane: Jungle, midLane: Mid, botLane: Bot, supportLane: Support}

type laneMask uint8

const allLanes laneMask = 1<<len(lanes) - 1

func laneBit(i int) laneMask { return 1 << i }

func (m laneMask) count() int { return bits.OnesCount8(uint8(m)) }

func (m laneMask) roles() []Role {
	var out []Role
	for i, role := range lanes {
		if m&laneBit(i) != 0 {
			out = append(out, role)
		}
	}
	return out
}

func laneSetOf(roles []Role) laneMask {
	var set laneMask
	for _, role := range roles {
		if lane := laneIndex(role); lane >= 0 {
			set |= laneBit(lane)
		}
	}
	return set
}

func laneIndex(role Role) int {
	for i, lane := range lanes {
		if lane == role {
			return i
		}
	}
	return -1
}

type roleCounts [len(lanes)]int

func (c roleCounts) mask() laneMask {
	var out laneMask
	for i, n := range c {
		if n > 0 {
			out |= laneBit(i)
		}
	}
	return out
}

func (c roleCounts) in(open laneMask) []RoleCount {
	var out []RoleCount
	for i, role := range lanes {
		if c[i] > 0 && open&laneBit(i) != 0 {
			out = append(out, RoleCount{role, c[i]})
		}
	}
	return out
}

func validLockedPicks(locks []LockedPick) bool {
	if len(locks) > len(lanes) {
		return false
	}
	ids, assigned := make(map[int]bool), make(map[Role]bool)
	for _, lock := range locks {
		if lock.ChampionID <= 0 || ids[lock.ChampionID] ||
			(lock.AssignedRole != "" && (!lock.AssignedRole.isLane() || assigned[lock.AssignedRole])) {
			return false
		}
		ids[lock.ChampionID] = true
		assigned[lock.AssignedRole] = true
	}
	return true
}

type rolePick struct{ id, lane int }

type lineup struct {
	game string
	side Side
	team string
}

type rolePlacement struct {
	filled   laneMask
	fills    [1 << len(lanes)]bool // fills[s] reports that some maximum placement fills exactly the lanes in s
	partners map[rolePick]laneMask
	fixed    [len(lanes)]int
}

func (p rolePlacement) placementLanes() [][]Role {
	var out [][]Role
	for set, ok := range p.fills {
		if ok {
			out = append(out, laneMask(set).roles())
		}
	}
	return out
}

type roleAnalysis struct {
	rolePlacement
	summary *RoleFit
	roles   map[int]roleCounts
	lineups map[lineup]map[rolePick]struct{}
}

func analyzeRoles(locks []LockedPick, facts []draftFact) roleAnalysis {
	if len(locks) == 0 {
		return roleAnalysis{rolePlacement: feasibleRoles(nil, nil)}
	}
	a := roleAnalysis{roles: make(map[int]roleCounts), lineups: make(map[lineup]map[rolePick]struct{})}
	for _, f := range facts {
		if f.Action != Pick || f.ChampionID == nil {
			continue
		}
		lane := laneIndex(f.role())
		if lane < 0 {
			continue
		}
		key := lineup{f.GameID, f.Side, f.TeamKey}
		if a.lineups[key] == nil {
			a.lineups[key] = make(map[rolePick]struct{})
		}
		pick := rolePick{*f.ChampionID, lane}
		if _, exists := a.lineups[key][pick]; !exists {
			a.lineups[key][pick] = struct{}{}
			counts := a.roles[pick.id]
			counts[lane]++
			a.roles[pick.id] = counts
		}
	}
	a.rolePlacement = feasibleRoles(locks, a.roles)
	a.summary = &RoleFit{DefinitelyFilled: []Role{}, Basis: "observed"}
	for _, lock := range locks {
		if lock.AssignedRole != "" {
			a.summary.Basis = "coach_and_observed"
			break
		}
	}
	for i, role := range lanes {
		if a.filled&laneBit(i) != 0 {
			a.summary.DefinitelyFilled = append(a.summary.DefinitelyFilled, role)
		}
	}
	return a
}

func feasibleRoles(locks []LockedPick, observed map[int]roleCounts) rolePlacement {
	var options [len(lanes)]laneMask
	for i, lock := range locks {
		if lane := laneIndex(lock.AssignedRole); lane >= 0 {
			options[i] = laneBit(lane)
		} else {
			options[i] = observed[lock.ChampionID].mask()
		}
	}
	best := -1
	placement := rolePlacement{partners: make(map[rolePick]laneMask)}
	chosen := make([]int, len(locks))
	var visit func(int, laneMask)
	visit = func(i int, used laneMask) {
		if i == len(locks) {
			size := used.count()
			if size < best {
				return
			}
			var assigned [len(lanes)]int
			for j, lane := range chosen {
				if lane >= 0 {
					assigned[lane] = locks[j].ChampionID
				}
			}
			if size > best {
				best, placement.filled, placement.fixed = size, used, assigned
				clear(placement.partners)
				placement.fills = [1 << len(lanes)]bool{}
			}
			placement.filled &= used
			placement.fills[used] = true
			for lane, id := range assigned {
				if id != placement.fixed[lane] {
					placement.fixed[lane] = 0
				}
				if id != 0 {
					placement.partners[rolePick{id, lane}] |= allLanes &^ used
				}
			}
			return
		}
		for lane := range lanes {
			if options[i]&laneBit(lane)&^used != 0 {
				chosen[i] = lane
				visit(i+1, used|laneBit(lane))
			}
		}
		// Unobserved or conflicting locks can be left unresolved; coach assignments are hard constraints.
		if locks[i].AssignedRole == "" {
			chosen[i] = -1
			visit(i+1, used)
		}
	}
	visit(0, 0)
	return placement
}

var duoPartners = [...]laneMask{
	topLane:     1 << midLane,
	jungleLane:  1 << midLane,
	midLane:     1<<topLane | 1<<jungleLane,
	botLane:     1 << supportLane,
	supportLane: 1 << botLane,
}

type pairSample struct {
	games int
	picks map[rolePick]int
}

func (s *pairSample) record(anchorID int, partners map[rolePick]struct{}, allowed laneMask) {
	s.games++
	for pick := range partners {
		if pick.id != anchorID && allowed&laneBit(pick.lane) != 0 {
			s.picks[pick]++
		}
	}
}

func (a roleAnalysis) pairEvidence(team string, role Role) map[int]*Synergy {
	best := make(map[int]*Synergy)
	for anchor, open := range a.partners {
		allowed := open & duoPartners[anchor.lane]
		if lane := laneIndex(role); lane >= 0 {
			allowed &= laneBit(lane)
		}
		if allowed == 0 {
			continue
		}
		primary, cohort := pairSample{picks: make(map[rolePick]int)}, pairSample{picks: make(map[rolePick]int)}
		for key, picks := range a.lineups {
			if _, ok := picks[anchor]; !ok {
				continue
			}
			cohort.record(anchor.id, picks, allowed)
			if key.team == team {
				primary.record(anchor.id, picks, allowed)
			}
		}
		sample, basis := cohort, "cohort"
		if primary.games >= minimumPrimaryGames {
			sample, basis = primary, "team"
		}
		for partner, count := range sample.picks {
			evidence := Synergy{anchor.id, lanes[anchor.lane], lanes[partner.lane], Frequency{count, sample.games}, basis}
			previous := best[partner.id]
			if c := compareSynergy(&evidence, previous); c < 0 || (c == 0 && cmp.Or(
				cmp.Compare(evidence.AnchorChampionID, previous.AnchorChampionID), cmp.Compare(evidence.AnchorRole, previous.AnchorRole),
				cmp.Compare(evidence.PartnerRole, previous.PartnerRole)) < 0) {
				best[partner.id] = &evidence
			}
		}
	}
	return best
}

func compareSynergy(a, b *Synergy) int {
	switch {
	case a == nil && b == nil:
		return 0
	case a == nil:
		return 1
	case b == nil:
		return -1
	}
	x, y := a.CoPicks, b.CoPicks
	return cmp.Or(cmp.Compare(int64(y.N)*int64(x.Total), int64(x.N)*int64(y.Total)), cmp.Compare(y.N, x.N))
}
