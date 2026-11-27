package draft

import (
	"errors"
	"reflect"
	"testing"
)

const (
	teamA TeamKey = "synthetic-a"
	teamB TeamKey = "synthetic-b"
)

func newTestSeries(t *testing.T, format Format) Series {
	t.Helper()
	s, err := NewSeries(format, teamA, teamB)
	if err != nil {
		t.Fatal(err)
	}
	if s.Teams() != [2]TeamKey{teamA, teamB} || s.Format() != format || s.Revision() != 0 {
		t.Fatalf("incorrect initial series: %v %v %v", s.Teams(), s.Format(), s.Revision())
	}
	return s
}

func advance(t *testing.T, before Series) func(Series, error) Series {
	return func(after Series, err error) Series {
		t.Helper()
		if err != nil {
			t.Fatal(err)
		}
		if after.Revision() != before.Revision()+1 {
			t.Fatalf("revision changed from %d to %d; want exactly one increment", before.Revision(), after.Revision())
		}
		return after
	}
}

func reject(t *testing.T, before Series, want error) func(Series, error) {
	return func(after Series, err error) {
		t.Helper()
		if !errors.Is(err, want) {
			t.Fatalf("got error %v, want %v", err, want)
		}
		if after.Revision() != before.Revision() || !reflect.DeepEqual(after.Games(), before.Games()) {
			t.Fatalf("rejected action changed revision or games: %v", err)
		}
	}
}

func TestSeriesSetup(t *testing.T) {
	for _, tc := range []struct {
		format Format
		a, b   TeamKey
		want   error
	}{
		{Format(1), teamA, teamB, ErrInvalidFormat},
		{Bo3, "", teamB, ErrInvalidTeam},
		{Bo3, teamA, "", ErrInvalidTeam},
		{Bo5, teamA, teamA, ErrInvalidTeam},
	} {
		if _, err := NewSeries(tc.format, tc.a, tc.b); !errors.Is(err, tc.want) {
			t.Fatalf("NewSeries(%v, %q, %q): got %v, want %v", tc.format, tc.a, tc.b, err, tc.want)
		}
	}
	s := newTestSeries(t, Bo3)
	if _, ok := s.Next(); ok || len(s.Games()) != 0 {
		t.Fatal("fresh series must wait for side selection")
	}
	reject(t, s, ErrNoActiveGame)(s.Apply(0, Action{Side: Blue, Kind: Ban}))
	reject(t, s, ErrUnknownTeam)(s.StartGame(0, "outsider"))
	s = advance(t, s)(s.StartGame(0, teamB))
	reject(t, s, ErrGameInProgress)(s.StartGame(s.Revision(), teamA))
	reject(t, s, ErrNothingToUndo)(s.Undo(s.Revision()))
}

func TestSimulationAndStaleRevisions(t *testing.T) {
	s := newTestSeries(t, Bo3)
	s = advance(t, s)(s.StartGame(0, teamA))
	stale := s.Revision()
	first := Action{Side: Blue, Kind: Ban, ChampionID: 10001}
	second := Action{Side: Red, Kind: Ban, ChampionID: 10002}
	branch, err := s.Simulate(stale, first, second)
	if err != nil {
		t.Fatal(err)
	}
	if got := branch.Games()[0].Actions; !reflect.DeepEqual(got, []Action{first, second}) {
		t.Fatalf("simulated actions: got %v", got)
	}
	if s.Revision() != stale || len(s.Games()[0].Actions) != 0 || s.Score() != [2]int{} {
		t.Fatal("simulation mutated the live state")
	}
	reject(t, s, ErrWrongTurn)(s.Simulate(stale, first, first))
	s = advance(t, s)(s.Apply(stale, first))
	games := s.Games()
	games[0].Actions[0] = second
	games[0].Winner = teamB
	if g := s.Games()[0]; g.Winner != "" || !reflect.DeepEqual(g.Actions, []Action{first}) {
		t.Fatalf("editing a returned view changed the draft: %+v", g)
	}
	reject(t, s, ErrStaleRevision)(s.Apply(stale, second))
	reject(t, s, ErrStaleRevision)(s.Undo(stale))
	reject(t, s, ErrStaleRevision)(s.RecordWinner(stale, teamA))
	reject(t, s, ErrStaleRevision)(s.StartGame(stale, teamB))
	reject(t, s, ErrStaleRevision)(s.Simulate(stale))
	beforeUndo := s.Revision()
	s = advance(t, s)(s.Undo(beforeUndo))
	reject(t, s, ErrStaleRevision)(s.Apply(beforeUndo, first))
	s = advance(t, s)(s.Apply(s.Revision(), first))
	if got := s.Games()[0].Actions; !reflect.DeepEqual(got, []Action{first}) {
		t.Fatalf("undo/replay: got %v", got)
	}
}

func FuzzSeries(f *testing.F) {
	f.Add(false, []byte{0, 0, 0})
	f.Add(false, []byte{1, 0, 1, 0, 1, 1, 1, 1, 0})
	f.Add(true, []byte{0, 0, 0, 0, 0})
	f.Add(true, []byte{0, 1, 1, 0, 1, 4, 6, 12, 15, 20})
	f.Fuzz(func(t *testing.T, bestOfFive bool, input []byte) {
		format, clinch := Bo3, 2
		if bestOfFive {
			format, clinch = Bo5, 3
		}
		choice := func(i int) byte {
			if i < len(input) {
				return input[i]
			}
			return byte(i)
		}
		s := newTestSeries(t, format)
		var score [2]int
		var revision Revision
		var history []Game
		var earlierPicks []ChampionID
		for game := 1; game <= int(format); game++ {
			blue, red := teamA, teamB
			if (game%2 == 0) != (choice(game-1)&2 != 0) {
				blue, red = red, blue
			}
			s = advance(t, s)(s.StartGame(revision, blue))
			revision++
			reject(t, s, ErrDraftIncomplete)(s.RecordWinner(revision, blue))
			g := Game{Number: game, BlueTeam: blue, RedTeam: red}
			var gamePicks []ChampionID
			for i, side := range "BRBRBRBRRBBRRBRBRBBR" {
				step := i + 1
				phase, kind := Ban1, Ban
				switch {
				case step >= 17:
					phase, kind = Pick2, Pick
				case step >= 13:
					phase = Ban2
				case step >= 7:
					phase, kind = Pick1, Pick
				}
				expectedSide, team, otherSide := Blue, blue, Red
				if side == 'R' {
					expectedSide, team, otherSide = Red, red, Blue
				}
				want := Turn{Step: step, Side: expectedSide, Kind: kind, Phase: phase, Team: team}
				if turn, ok := s.Next(); !ok || turn != want {
					t.Fatalf("game %d step %d: got %+v (%v), want %+v", game, step, turn, ok, want)
				}
				flags := choice(int(format) + 20*(game-1) + i)
				id := ChampionID(20000 + 100*game + step)
				switch {
				case step == 1:
					id = 10000 // Reuse the same ban in every game.
				case step == 7 && game > 1:
					id = history[game-2].Actions[5].ChampionID // Pick a prior-game ban.
				case kind == Ban && step != 6 && flags&1 != 0:
					id = 0
				}
				reject(t, s, ErrWrongTurn)(s.Apply(revision, Action{otherSide, kind, id}))
				otherKind := Ban
				if kind == Ban {
					otherKind = Pick
				}
				reject(t, s, ErrWrongTurn)(s.Apply(revision, Action{expectedSide, otherKind, id}))
				reject(t, s, ErrInvalidChampion)(s.Apply(revision, Action{expectedSide, kind, -1}))
				if kind == Pick {
					reject(t, s, ErrInvalidChampion)(s.Apply(revision, Action{expectedSide, kind, 0}))
				}
				if step > 1 {
					reject(t, s, ErrChampionUsed)(s.Apply(revision, Action{expectedSide, kind, g.Actions[0].ChampionID}))
				}
				if len(gamePicks) != 0 {
					reject(t, s, ErrChampionUsed)(s.Apply(revision, Action{expectedSide, kind, gamePicks[0]}))
				}
				for _, previous := range earlierPicks {
					reject(t, s, ErrFearless)(s.Apply(revision, Action{expectedSide, kind, previous}))
				}
				action := Action{expectedSide, kind, id}
				if flags&2 != 0 || step == 20 {
					// Try a different champion first; the undone action must not persist.
					trial := Action{expectedSide, kind, ChampionID(30000 + step)}
					before := s
					s = advance(t, s)(s.Apply(revision, trial))
					s = advance(t, s)(s.Undo(revision + 1))
					revision += 2
					if got, ok := s.Next(); !ok || got != want || !reflect.DeepEqual(s.Games(), before.Games()) {
						t.Fatalf("game %d step %d: undo did not restore the board", game, step)
					}
				}
				s = advance(t, s)(s.Apply(revision, action))
				revision++
				g.Actions = append(g.Actions, action)
				if kind == Pick {
					gamePicks = append(gamePicks, action.ChampionID)
				}
			}
			if _, ok := s.Next(); ok || s.Score() != score {
				t.Fatal("a completed draft cannot take another action or score itself")
			}
			reject(t, s, ErrDraftComplete)(s.Apply(revision, Action{Red, Pick, 40000}))
			reject(t, s, ErrGameInProgress)(s.StartGame(revision, red))
			reject(t, s, ErrUnknownTeam)(s.RecordWinner(revision, "outsider"))
			winnerIdx := int(choice(game-1) & 1)
			g.Winner = [2]TeamKey{teamA, teamB}[winnerIdx]
			s = advance(t, s)(s.RecordWinner(revision, g.Winner))
			revision++
			score[winnerIdx]++
			history = append(history, g)
			earlierPicks = append(earlierPicks, gamePicks...)
			if got := s.Games(); !reflect.DeepEqual(got, history) {
				t.Fatalf("game %d: got history %+v, want %+v", game, got, history)
			}
			if got := s.Score(); got != score {
				t.Fatalf("game %d: got score %v, want %v", game, got, score)
			}
			reject(t, s, ErrNoActiveGame)(s.RecordWinner(revision, g.Winner))
			reject(t, s, ErrNoActiveGame)(s.Undo(revision))
			winner, over := s.Winner()
			if score[winnerIdx] == clinch {
				if !over || winner != g.Winner {
					t.Fatalf("game %d: got winner %q (%v), want %q", game, winner, over, g.Winner)
				}
				reject(t, s, ErrSeriesComplete)(s.StartGame(revision, blue))
				return
			}
			if over || winner != "" {
				t.Fatalf("game %d: series ended before a team clinched", game)
			}
		}
		t.Fatal("series did not clinch within its game limit")
	})
}
