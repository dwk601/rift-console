package draftapi

import (
	"net/http"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
)

func (a api) listSeries(w http.ResponseWriter, r *http.Request) error {
	rows, err := a.store.ListSeries(r.Context())
	if err != nil {
		return err
	}
	out := make([]SeriesSummary, 0, len(rows))
	for _, row := range rows {
		out = append(out, SeriesSummary{row.ID, row.Format, [2]draft.TeamKey{row.TeamA, row.TeamB}, row.Revision})
	}
	writeJSON(w, http.StatusOK, SeriesList{out})
	return nil
}

func (a api) createSeries(w http.ResponseWriter, r *http.Request) error {
	var req CreateSeriesRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if len(req.Teams) != 2 {
		return invalidRequest
	}
	ctx := r.Context()
	c, err := a.catalog(ctx)
	if err != nil {
		return err
	}
	if err := c.checkTeams(req.Teams...); err != nil {
		return err
	}
	saved, err := a.store.CreateSeries(ctx, req.Format, req.Teams[0], req.Teams[1])
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, makeBoard(saved, c))
	return nil
}

func (a api) getSeries(w http.ResponseWriter, r *http.Request) error {
	saved, err := a.savedSeries(r)
	if err != nil {
		return err
	}
	c, err := a.catalog(r.Context())
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, makeBoard(saved, c))
	return nil
}

func (in ActionInput) draftAction() (draft.Action, error) {
	if (in.Side != draft.Blue && in.Side != draft.Red) || (in.Kind != draft.Ban && in.Kind != draft.Pick) || in.ChampionID == nil {
		return draft.Action{}, invalidRequest
	}
	return draft.Action{Side: in.Side, Kind: in.Kind, ChampionID: *in.ChampionID}, nil
}

func (in CommandRequest) command() (appstore.Command, error) {
	cmd := appstore.Command{Kind: in.Kind}
	switch in.Kind {
	case appstore.StartGame, appstore.RecordWinner:
		if in.TeamKey != nil && in.Action == nil {
			cmd.Team = *in.TeamKey
			return cmd, nil
		}
	case appstore.ApplyAction:
		if in.Action != nil && in.TeamKey == nil {
			var err error
			cmd.Action, err = in.Action.draftAction()
			return cmd, err
		}
	case appstore.UndoAction:
		if in.TeamKey == nil && in.Action == nil {
			return cmd, nil
		}
	}
	return appstore.Command{}, invalidRequest
}

func (a api) applyCommand(w http.ResponseWriter, r *http.Request) error {
	var req CommandRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if req.Revision == nil {
		return invalidRequest
	}
	cmd, err := req.command()
	if err != nil {
		return err
	}
	saved, err := a.currentSeries(r, *req.Revision)
	if err != nil {
		return err
	}
	ctx := r.Context()
	c, err := a.catalogForSeries(ctx, saved)
	if err != nil {
		return err
	}
	switch cmd.Kind {
	case appstore.StartGame, appstore.RecordWinner:
		err = c.checkTeams(cmd.Team)
	case appstore.ApplyAction:
		err = c.checkAction(cmd.Action)
	}
	if err != nil {
		return err
	}
	// The store compares the revision again while holding the write lock.
	next, err := a.store.ApplyCommand(ctx, saved.ID, *req.Revision, cmd)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, makeBoard(next, c))
	return nil
}

func checkedActions(c catalog, in []ActionInput, allowSkip bool) ([]draft.Action, error) {
	out := make([]draft.Action, 0, len(in))
	for _, entry := range in {
		action, err := entry.draftAction()
		if err != nil {
			return nil, err
		}
		if !allowSkip && action.ChampionID == 0 {
			return nil, invalidRequest
		}
		if err := c.checkAction(action); err != nil {
			return nil, err
		}
		out = append(out, action)
	}
	return out, nil
}

func (a api) simulate(w http.ResponseWriter, r *http.Request) error {
	var req SimulationRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if req.Revision == nil || len(req.Actions) == 0 || len(req.Actions) > 20 {
		return invalidRequest
	}
	saved, err := a.currentSeries(r, *req.Revision)
	if err != nil {
		return err
	}
	c, err := a.catalogForSeries(r.Context(), saved)
	if err != nil {
		return err
	}
	actions, err := checkedActions(c, req.Actions, true)
	if err != nil {
		return err
	}
	branch, err := saved.State.Simulate(*req.Revision, actions...)
	if err != nil {
		return err
	}
	saved.State = branch
	writeJSON(w, http.StatusOK, SimulationResult{*req.Revision, makeBoard(saved, c)})
	return nil
}
