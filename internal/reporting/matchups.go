package reporting

import (
	"cmp"
	"context"
	"fmt"

	"github.com/jackc/pgx/v5"
)

type MatchupRequest struct {
	Filters         Filters
	BlueLockedPicks []LockedPick
	RedLockedPicks  []LockedPick
}

type MatchupReport struct {
	Cohort   Cohort        `json:"cohort"`
	Matchups []LaneMatchup `json:"matchups"`
}

type LaneMatchup struct {
	Role           Role      `json:"role"`
	BlueChampionID int       `json:"blueChampionId"`
	RedChampionID  int       `json:"redChampionId"`
	BlueWins       Frequency `json:"blueWins"`
	RedWins        Frequency `json:"redWins"`
}

type Counter struct {
	AnchorChampionID int       `json:"anchorChampionId"`
	Role             Role      `json:"role"`
	Side             Side      `json:"side"`
	Wins             Frequency `json:"wins"`
}

func (s *Service) Matchups(ctx context.Context, req MatchupRequest) (MatchupReport, error) {
	if err := req.Filters.validate(); err != nil {
		return MatchupReport{}, err
	}
	if !validBoardLocks(req.BlueLockedPicks, req.RedLockedPicks) {
		return MatchupReport{}, fmt.Errorf("%w: expected distinct locked champions and assigned lanes per side", ErrInvalidFilter)
	}
	return readReport(ctx, s, func(tx pgx.Tx) (MatchupReport, error) {
		cohort, games, err := selectCohort(ctx, tx, req.Filters)
		if err != nil {
			return MatchupReport{}, err
		}
		out := MatchupReport{Cohort: cohort, Matchups: []LaneMatchup{}}
		if len(req.BlueLockedPicks) == 0 || len(req.RedLockedPicks) == 0 {
			return out, nil
		}
		history, err := readLaneHistory(ctx, tx, games)
		if err != nil {
			return MatchupReport{}, err
		}
		blue := feasibleRoles(req.BlueLockedPicks, history.roles)
		red := feasibleRoles(req.RedLockedPicks, history.roles)
		out.Matchups = history.board(blue, red)
		return out, nil
	})
}

type matchupEvidence struct {
	history       laneHistory
	target, other rolePlacement
	side          Side
}

func (r RecommendationRequest) readMatchupEvidence(ctx context.Context, tx pgx.Tx, games []game) (matchupEvidence, error) {
	if len(r.OpposingLockedPicks) == 0 || (len(r.LockedPicks) == 0 && len(r.EligibleChampionIDs) == 0) {
		return matchupEvidence{}, nil
	}
	history, err := readLaneHistory(ctx, tx, games)
	if err != nil {
		return matchupEvidence{}, err
	}
	side := r.Side
	if r.Action == Ban {
		side = opposite(side)
	}
	return matchupEvidence{
		history: history, side: side,
		target: feasibleRoles(r.LockedPicks, history.roles), other: feasibleRoles(r.OpposingLockedPicks, history.roles),
	}, nil
}

func (e matchupEvidence) board() []LaneMatchup {
	if e.side == Red {
		return e.history.board(e.other, e.target)
	}
	return e.history.board(e.target, e.other)
}

func (e matchupEvidence) counter(id int, role Role, own rolePlacement) *Counter {
	return e.history.counter(id, e.side, role, own, e.other)
}

func opposite(side Side) Side {
	if side == Blue {
		return Red
	}
	return Blue
}

func validBoardLocks(a, b []LockedPick) bool {
	if !validLockedPicks(a) || !validLockedPicks(b) {
		return false
	}
	for _, left := range a {
		for _, right := range b {
			if left.ChampionID == right.ChampionID {
				return false
			}
		}
	}
	return true
}

type laneFact struct {
	GameID     string
	Side       Side
	ChampionID *int
	SourceRole *string
	Won        *bool
}

type matchupKey struct {
	Role                   Role
	Side                   Side
	ChampionID, OpponentID int
}

type laneHistory struct {
	counts map[matchupKey]Frequency
	roles  map[int]roleCounts
}

func readLaneHistory(ctx context.Context, tx pgx.Tx, games []game) (laneHistory, error) {
	if len(games) == 0 {
		return laneHistory{}, nil
	}
	ids := make([]string, 0, len(games))
	seen := make(map[string]bool, len(games))
	for _, game := range games {
		if !seen[game.ID] {
			ids = append(ids, game.ID)
			seen[game.ID] = true
		}
	}
	rows, err := selectRows[laneFact](ctx, tx, "lane matchups", sqlFile("lane_matchups"), ids)
	if err != nil {
		return laneHistory{}, err
	}
	return countLaneHistory(rows), nil
}

type laneSlot struct {
	id        int
	known     bool
	won       bool
	present   bool
	ambiguous bool
}

func (s *laneSlot) add(f laneFact) {
	next := laneSlot{present: true, id: valueOrZero(f.ChampionID), known: f.Won != nil, won: valueOrZero(f.Won)}
	switch {
	case !s.present:
		*s = next
	case *s != next:
		s.ambiguous = true
	}
}

func valueOrZero[T any](ptr *T) (zero T) {
	if ptr != nil {
		return *ptr
	}
	return zero
}

func countLaneHistory(facts []laneFact) laneHistory {
	type gameLane struct {
		game string
		lane int
	}
	type slots struct{ blue, red laneSlot }
	byGame := make(map[gameLane]slots)
	for _, f := range facts {
		lane := laneIndex(parseRole(f.SourceRole))
		if lane < 0 {
			continue
		}
		key := gameLane{f.GameID, lane}
		pair := byGame[key]
		switch f.Side {
		case Blue:
			pair.blue.add(f)
		case Red:
			pair.red.add(f)
		default:
			continue
		}
		byGame[key] = pair
	}
	history := laneHistory{counts: make(map[matchupKey]Frequency), roles: make(map[int]roleCounts)}
	for key, pair := range byGame {
		blue, red := pair.blue, pair.red
		for _, slot := range [...]laneSlot{blue, red} {
			if slot.id > 0 && !slot.ambiguous {
				roles := history.roles[slot.id]
				roles[key.lane]++
				history.roles[slot.id] = roles
			}
		}
		if blue.id <= 0 || red.id <= 0 || blue.id == red.id || blue.ambiguous || red.ambiguous ||
			!blue.known || !red.known || blue.won == red.won {
			continue
		}
		role := lanes[key.lane]
		history.record(matchupKey{role, Blue, blue.id, red.id}, blue.won)
		history.record(matchupKey{role, Red, red.id, blue.id}, red.won)
	}
	return history
}

func (h laneHistory) record(key matchupKey, won bool) {
	count := h.counts[key]
	count.Total++
	if won {
		count.N++
	}
	h.counts[key] = count
}

func (h laneHistory) board(blue, red rolePlacement) []LaneMatchup {
	out := []LaneMatchup{}
	for i, role := range lanes {
		b, r := blue.fixed[i], red.fixed[i]
		wins := h.counts[matchupKey{role, Blue, b, r}]
		if wins.Total > 0 {
			out = append(out, LaneMatchup{role, b, r, wins, h.counts[matchupKey{role, Red, r, b}]})
		}
	}
	return out
}

func (h laneHistory) counter(id int, side Side, role Role, own, opposing rolePlacement) *Counter {
	var best *Counter
	for i, anchor := range opposing.fixed {
		lane := lanes[i]
		if anchor == 0 || own.filled&laneBit(i) != 0 || (role != "" && role != lane) {
			continue
		}
		wins := h.counts[matchupKey{lane, side, id, anchor}]
		if wins.N <= wins.Total-wins.N {
			continue
		}
		c := Counter{anchor, lane, side, wins}
		if compareCounter(&c, best) < 0 {
			best = &c
		}
	}
	return best
}

func compareCounter(a, b *Counter) int {
	switch {
	case a == nil && b == nil:
		return 0
	case a == nil:
		return 1
	case b == nil:
		return -1
	}
	x, y := a.Wins, b.Wins
	return cmp.Or(cmp.Compare(int64(y.N)*int64(x.Total), int64(x.N)*int64(y.Total)), cmp.Compare(y.N, x.N))
}
