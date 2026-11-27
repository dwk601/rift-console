package appstore

import "riftconsole/internal/draft"

type CommandKind string

const (
	StartGame    CommandKind = "start_game"
	ApplyAction  CommandKind = "apply"
	UndoAction   CommandKind = "undo"
	RecordWinner CommandKind = "record_winner"
)

type Command struct {
	Kind   CommandKind
	Team   draft.TeamKey
	Action draft.Action
}

type HistoryEntry struct {
	Revision draft.Revision
	Command  Command
}

// Apply validates the command against the given snapshot without persisting it.
func (c Command) Apply(state draft.Series, expected draft.Revision) (draft.Series, error) {
	switch c.Kind {
	case StartGame, RecordWinner:
		if !validTeam(c.Team) || c.Action != (draft.Action{}) {
			return state, ErrInvalid
		}
		if c.Kind == StartGame {
			return state.StartGame(expected, c.Team)
		}
		return state.RecordWinner(expected, c.Team)
	case ApplyAction:
		if c.Team != "" {
			return state, ErrInvalid
		}
		return state.Apply(expected, c.Action)
	case UndoAction:
		if c.Team != "" || c.Action != (draft.Action{}) {
			return state, ErrInvalid
		}
		return state.Undo(expected)
	default:
		return state, ErrInvalid
	}
}
