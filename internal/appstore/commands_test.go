package appstore_test

import (
	"errors"
	"testing"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
)

func TestDraftCommandContract(t *testing.T) {
	state, err := draft.NewSeries(draft.Bo3, "scratch-a", "scratch-b")
	if err != nil {
		t.Fatal(err)
	}
	emptyBan := draft.Action{Side: draft.Blue, Kind: draft.Ban}
	steps := []struct {
		command  appstore.Command
		expected draft.Revision
		wantErr  error
		wantRev  draft.Revision
	}{
		{appstore.Command{Kind: appstore.StartGame, Team: "scratch-a", Action: emptyBan}, 0, appstore.ErrInvalid, 0},
		{appstore.Command{Kind: appstore.StartGame, Team: "scratch-b"}, 0, nil, 1},
		{appstore.Command{Kind: appstore.ApplyAction, Action: emptyBan}, 0, draft.ErrStaleRevision, 1},
		{appstore.Command{Kind: appstore.ApplyAction, Action: draft.Action{Side: draft.Red, Kind: draft.Ban}}, 1, draft.ErrWrongTurn, 1},
		{appstore.Command{Kind: appstore.ApplyAction, Action: emptyBan}, 1, nil, 2},
		{appstore.Command{Kind: appstore.UndoAction, Team: "scratch-b"}, 2, appstore.ErrInvalid, 2},
		{appstore.Command{Kind: appstore.UndoAction}, 2, nil, 3},
		{appstore.Command{Kind: appstore.RecordWinner, Team: "scratch-b"}, 3, draft.ErrDraftIncomplete, 3},
	}
	for i, step := range steps {
		state, err = step.command.Apply(state, step.expected)
		if !errors.Is(err, step.wantErr) || state.Revision() != step.wantRev {
			t.Fatalf("command %d: got revision %d and error %v; want revision %d and error %v", i, state.Revision(), err, step.wantRev, step.wantErr)
		}
	}
	game := state.Games()[0]
	if game.BlueTeam != "scratch-b" || len(game.Actions) != 0 || game.Winner != "" {
		t.Fatal("history after undo and rejected winner does not match the live draft")
	}
}
