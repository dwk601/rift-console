package draftapi

import (
	"context"
	"fmt"
	"math"
	"net/http"
	"strconv"

	"riftconsole/internal/appstore"
)

func planGame(r *http.Request) (appstore.PlanGame, error) {
	series, err := seriesID(r)
	if err != nil {
		return appstore.PlanGame{}, err
	}
	id, err := strconv.ParseInt(r.PathValue("planID"), 10, 64)
	if err != nil || id <= 0 {
		return appstore.PlanGame{}, invalidRequest
	}
	game, err := strconv.Atoi(r.PathValue("gameNumber"))
	if err != nil || game < 1 || game > 5 {
		return appstore.PlanGame{}, invalidRequest
	}
	return appstore.PlanGame{SeriesID: series, PlanID: appstore.PlanID(id), GameNumber: game}, nil
}

func (a api) checkGamePlan(ctx context.Context, details appstore.GamePlan) error {
	if err := details.Validate(); err != nil {
		return err
	}
	c, err := a.catalog(ctx)
	if err != nil {
		return err
	}
	for _, id := range details.PriorityBans {
		if !c.champions[id] {
			return unknownChampion
		}
	}
	if details.FirstPickTarget != nil && !c.champions[*details.FirstPickTarget] {
		return unknownChampion
	}
	for _, id := range details.FlexPicks {
		if !c.champions[id] {
			return unknownChampion
		}
	}
	return nil
}

func (a api) createGamePlan(w http.ResponseWriter, r *http.Request, req InitialGamePlan) error {
	series, err := seriesID(r)
	if err != nil {
		return err
	}
	if req.GameNumber < 1 || req.GameNumber > 5 {
		return invalidRequest
	}
	ctx := r.Context()
	if err := a.checkGamePlan(ctx, req.GamePlan); err != nil {
		return err
	}
	stored, err := a.store.CreateGamePlan(ctx, series, req.GameNumber, req.GamePlan)
	if err != nil {
		return err
	}
	w.Header().Set("Location", fmt.Sprintf("%sseries/%d/plans/%d/games/%d/revisions", Prefix, series, stored.ID, req.GameNumber))
	writeJSON(w, http.StatusCreated, planView(stored))
	return nil
}

func (a api) listPlanRevisions(w http.ResponseWriter, r *http.Request) error {
	game, err := planGame(r)
	if err != nil {
		return err
	}
	revisions, err := a.store.ListPlanRevisions(r.Context(), game)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, PlanRevisionList{game.PlanID, game.GameNumber, revisions})
	return nil
}

func (a api) appendPlanRevision(w http.ResponseWriter, r *http.Request) error {
	game, err := planGame(r)
	if err != nil {
		return err
	}
	var req AppendPlanRevisionRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if req.ExpectedRevision == nil || *req.ExpectedRevision < 0 || *req.ExpectedRevision == math.MaxInt64 {
		return invalidRequest
	}
	ctx := r.Context()
	if err := a.checkGamePlan(ctx, req.GamePlan); err != nil {
		return err
	}
	stored, err := a.store.AppendPlanRevision(ctx, game, *req.ExpectedRevision, req.GamePlan)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, stored)
	return nil
}
