package draft

import "errors"

type (
	TeamKey    string
	ChampionID int32
	Revision   uint64
	Format     int
	Side       string
	Kind       string
	Phase      string
)

const (
	Bo3 Format = 3
	Bo5 Format = 5

	Blue Side = "blue"
	Red  Side = "red"

	Ban  Kind = "ban"
	Pick Kind = "pick"

	Ban1  Phase = "ban1"
	Pick1 Phase = "pick1"
	Ban2  Phase = "ban2"
	Pick2 Phase = "pick2"
)

var (
	ErrInvalidFormat   = errors.New("draft: expected Bo3 or Bo5")
	ErrInvalidTeam     = errors.New("draft: expected distinct nonempty series teams")
	ErrUnknownTeam     = errors.New("draft: team is not in the series")
	ErrStaleRevision   = errors.New("draft: stale revision")
	ErrSeriesComplete  = errors.New("draft: series is complete")
	ErrGameInProgress  = errors.New("draft: current game needs a result")
	ErrNoActiveGame    = errors.New("draft: no active game")
	ErrDraftComplete   = errors.New("draft: draft is complete")
	ErrDraftIncomplete = errors.New("draft: draft is incomplete")
	ErrWrongTurn       = errors.New("draft: action does not match the next side and kind")
	ErrInvalidChampion = errors.New("draft: expected a positive champion ID or zero for a skipped ban")
	ErrChampionUsed    = errors.New("draft: champion already picked or banned in this game")
	ErrFearless        = errors.New("draft: champion picked in an earlier game")
	ErrNothingToUndo   = errors.New("draft: no draft action to undo")
)

type Action struct {
	Side       Side
	Kind       Kind
	ChampionID ChampionID // Zero records an empty ban, never an empty pick.
}

type Turn struct {
	Step  int
	Side  Side
	Kind  Kind
	Phase Phase
	Team  TeamKey
}

var order = [...]struct {
	phase Phase
	side  Side
}{
	{Ban1, Blue}, {Ban1, Red}, {Ban1, Blue}, {Ban1, Red}, {Ban1, Blue}, {Ban1, Red},
	{Pick1, Blue}, {Pick1, Red}, {Pick1, Red}, {Pick1, Blue}, {Pick1, Blue}, {Pick1, Red},
	{Ban2, Red}, {Ban2, Blue}, {Ban2, Red}, {Ban2, Blue},
	{Pick2, Red}, {Pick2, Blue}, {Pick2, Blue}, {Pick2, Red},
}

type Game struct {
	Number   int
	BlueTeam TeamKey
	RedTeam  TeamKey
	Actions  []Action
	Winner   TeamKey
}

type game struct {
	blue, red TeamKey
	winner    TeamKey
	actions   [len(order)]Action
	steps     int
}

// Series is an immutable snapshot. Callers must compare expected revisions against
// their current authoritative snapshot and serialize replacing it with a successor.
type Series struct {
	format   Format
	teams    [2]TeamKey
	revision Revision
	games    [Bo5]game
	started  int
}

func NewSeries(format Format, teamA, teamB TeamKey) (Series, error) {
	if format != Bo3 && format != Bo5 {
		return Series{}, ErrInvalidFormat
	}
	if teamA == "" || teamB == "" || teamA == teamB {
		return Series{}, ErrInvalidTeam
	}
	return Series{format: format, teams: [2]TeamKey{teamA, teamB}}, nil
}

func (s Series) Format() Format     { return s.format }
func (s Series) Teams() [2]TeamKey  { return s.teams }
func (s Series) Revision() Revision { return s.revision }

func (s Series) Games() []Game {
	games := make([]Game, s.started)
	for i := range games {
		g := &s.games[i]
		games[i] = Game{
			Number: i + 1, BlueTeam: g.blue, RedTeam: g.red, Winner: g.winner,
			Actions: append([]Action(nil), g.actions[:g.steps]...),
		}
	}
	return games
}

// Score returns recorded wins in Teams order, regardless of in-game sides.
func (s Series) Score() [2]int {
	var score [2]int
	for _, g := range s.games[:s.started] {
		switch g.winner {
		case s.teams[0]:
			score[0]++
		case s.teams[1]:
			score[1]++
		}
	}
	return score
}

func (s Series) Winner() (TeamKey, bool) {
	for i, wins := range s.Score() {
		if wins > int(s.format)/2 {
			return s.teams[i], true
		}
	}
	return "", false
}

func (s Series) Next() (Turn, bool) {
	if !s.active() {
		return Turn{}, false
	}
	return s.games[s.started-1].next()
}

func (s Series) RemainingOwnPhaseTurns() int {
	turn, ok := s.Next()
	if !ok {
		return 0
	}
	count := 0
	for _, step := range order[turn.Step-1:] {
		if step.phase != turn.Phase {
			break
		}
		if step.side == turn.Side {
			count++
		}
	}
	return count
}

func (g *game) next() (Turn, bool) {
	if g.steps == len(order) {
		return Turn{}, false
	}
	step := order[g.steps]
	kind := Ban
	if step.phase == Pick1 || step.phase == Pick2 {
		kind = Pick
	}
	team := g.blue
	if step.side == Red {
		team = g.red
	}
	return Turn{Step: g.steps + 1, Side: step.side, Kind: kind, Phase: step.phase, Team: team}, true
}

func (s *Series) active() bool {
	return s.started != 0 && s.games[s.started-1].winner == ""
}

func (s *Series) checkRevision(expected Revision) error {
	if expected != s.revision {
		return ErrStaleRevision
	}
	if s.format == 0 {
		return ErrInvalidFormat
	}
	return nil
}

func (s Series) StartGame(expected Revision, blue TeamKey) (Series, error) {
	if err := s.checkRevision(expected); err != nil {
		return s, err
	}
	if s.active() {
		return s, ErrGameInProgress
	}
	if _, done := s.Winner(); done {
		return s, ErrSeriesComplete
	}
	var red TeamKey
	switch blue {
	case s.teams[0]:
		red = s.teams[1]
	case s.teams[1]:
		red = s.teams[0]
	default:
		return s, ErrUnknownTeam
	}
	s.games[s.started] = game{blue: blue, red: red}
	s.started++
	s.revision++
	return s, nil
}

func (s Series) Apply(expected Revision, action Action) (Series, error) {
	if err := s.checkRevision(expected); err != nil {
		return s, err
	}
	if !s.active() {
		return s, ErrNoActiveGame
	}
	g := &s.games[s.started-1]
	turn, ok := g.next()
	if !ok {
		return s, ErrDraftComplete
	}
	if action.Side != turn.Side || action.Kind != turn.Kind {
		return s, ErrWrongTurn
	}
	id := action.ChampionID
	if id < 0 || id == 0 && action.Kind == Pick {
		return s, ErrInvalidChampion
	}
	if id != 0 {
		for _, previous := range g.actions[:g.steps] {
			if previous.ChampionID == id {
				return s, ErrChampionUsed
			}
		}
		for _, previousGame := range s.games[:s.started-1] {
			for _, previous := range previousGame.actions[:previousGame.steps] {
				if previous.Kind == Pick && previous.ChampionID == id {
					return s, ErrFearless
				}
			}
		}
	}
	g.actions[g.steps] = action
	g.steps++
	s.revision++
	return s, nil
}

func (s Series) Undo(expected Revision) (Series, error) {
	if err := s.checkRevision(expected); err != nil {
		return s, err
	}
	if !s.active() {
		return s, ErrNoActiveGame
	}
	g := &s.games[s.started-1]
	if g.steps == 0 {
		return s, ErrNothingToUndo
	}
	g.steps--
	g.actions[g.steps] = Action{}
	s.revision++
	return s, nil
}

// Simulate returns a branch with the proposed actions applied, or the original
// snapshot if any action fails. Branch revisions do not advance the live series.
func (s Series) Simulate(expected Revision, actions ...Action) (Series, error) {
	if err := s.checkRevision(expected); err != nil {
		return s, err
	}
	branch := s
	for _, action := range actions {
		next, err := branch.Apply(branch.Revision(), action)
		if err != nil {
			return s, err
		}
		branch = next
	}
	return branch, nil
}

func (s Series) RecordWinner(expected Revision, winner TeamKey) (Series, error) {
	if err := s.checkRevision(expected); err != nil {
		return s, err
	}
	if !s.active() {
		return s, ErrNoActiveGame
	}
	if winner != s.teams[0] && winner != s.teams[1] {
		return s, ErrUnknownTeam
	}
	g := &s.games[s.started-1]
	if g.steps != len(order) {
		return s, ErrDraftIncomplete
	}
	g.winner = winner
	s.revision++
	return s, nil
}
