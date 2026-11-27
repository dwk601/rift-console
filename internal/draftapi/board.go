package draftapi

import (
	"slices"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
)

func actions(in []draft.Action) []Action {
	out := make([]Action, 0, len(in))
	for _, a := range in {
		out = append(out, Action{a.Side, a.Kind, a.ChampionID})
	}
	return out
}

func makeBoard(saved appstore.SavedSeries, c catalog) Board {
	s := saved.State
	games := s.Games()
	out := Board{
		SeriesID: saved.ID, Format: s.Format(), Teams: s.Teams(), Score: s.Score(), Revision: s.Revision(),
		Games: make([]Game, 0, len(games)), LegalChampionIDs: []int{}, Ineligible: []IneligibleChampion{},
	}
	for _, g := range games {
		out.Games = append(out.Games, Game{g.Number, g.BlueTeam, g.RedTeam, actions(g.Actions), g.Winner})
	}
	winner, done := s.Winner()
	out.WinnerTeamKey = winner
	var last draft.Game
	if len(games) != 0 {
		last = games[len(games)-1]
	}
	active := last.Number != 0 && last.Winner == ""
	turn, pending := s.Next()
	out.CanUndo = active && len(last.Actions) > 0
	out.CanStartGame = !active && !done
	out.CanFinishGame = active && !pending
	out.CanSkipBan = pending && turn.Kind == draft.Ban
	if pending {
		out.NextTurn = &Turn{turn.Step, turn.Side, turn.Kind, turn.Phase, turn.Team}
		out.LegalChampionIDs, out.Ineligible = eligibility(s, turn, c)
	}
	return out
}

func eligibility(s draft.Series, turn draft.Turn, c catalog) ([]int, []IneligibleChampion) {
	ids := make([]draft.ChampionID, 0, len(c.champions))
	for id := range c.champions {
		ids = append(ids, id)
	}
	slices.Sort(ids)
	legal := make([]int, 0, len(ids))
	excluded := []IneligibleChampion{}
	for _, id := range ids {
		if _, err := s.Apply(s.Revision(), draft.Action{Side: turn.Side, Kind: turn.Kind, ChampionID: id}); err != nil {
			excluded = append(excluded, IneligibleChampion{id, problemFor(err).Code})
		} else {
			legal = append(legal, int(id))
		}
	}
	return legal, excluded
}
