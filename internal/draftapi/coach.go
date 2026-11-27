package draftapi

import (
	"net/http"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
)

func planView(p appstore.CoachPlan) CoachPlan { return CoachPlan{p.ID, p.SeriesID, actions(p.Choices)} }

func (a api) listPlans(w http.ResponseWriter, r *http.Request) error {
	saved, err := a.savedSeries(r)
	if err != nil {
		return err
	}
	rows, err := a.store.ListPlans(r.Context(), saved.ID)
	if err != nil {
		return err
	}
	out := make([]CoachPlan, 0, len(rows))
	for _, row := range rows {
		out = append(out, planView(row))
	}
	available, err := a.store.PlanRevisionsAvailable(r.Context())
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, PlanList{Plans: out, GameRevisionsAvailable: available})
	return nil
}

func (a api) createPlan(w http.ResponseWriter, r *http.Request) error {
	var req CreatePlanRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if req.Game != nil {
		if req.Choices != nil {
			return invalidRequest
		}
		return a.createGamePlan(w, r, *req.Game)
	}
	if len(req.Choices) == 0 || len(req.Choices) > 20 {
		return invalidRequest
	}
	saved, err := a.savedSeries(r)
	if err != nil {
		return err
	}
	ctx := r.Context()
	c, err := a.catalogForSeries(ctx, saved)
	if err != nil {
		return err
	}
	choices, err := checkedActions(c, req.Choices, false)
	if err != nil {
		return err
	}
	stored, err := a.store.CreatePlan(ctx, saved.ID, choices)
	if err != nil {
		return err
	}
	writeJSON(w, http.StatusCreated, planView(stored))
	return nil
}

func tierView(t appstore.ChampionTier) ChampionTier {
	return ChampionTier{t.Team, t.Role, t.ChampionID, t.Tier}
}

func (a api) tierScope(r *http.Request) (draft.TeamKey, appstore.Role, catalog, error) {
	team, role := draft.TeamKey(r.PathValue("teamKey")), appstore.Role(r.PathValue("role"))
	if !role.Valid() {
		return "", "", catalog{}, invalidRequest
	}
	c, err := a.catalog(r.Context())
	if err != nil {
		return "", "", catalog{}, err
	}
	return team, role, c, c.checkTeams(team)
}

func (a api) listTiers(w http.ResponseWriter, r *http.Request) error {
	team, role, _, err := a.tierScope(r)
	if err != nil {
		return err
	}
	rows, err := a.store.ListTiers(r.Context(), team, role)
	if err != nil {
		return err
	}
	out := make([]ChampionTier, 0, len(rows))
	for _, row := range rows {
		out = append(out, tierView(row))
	}
	writeJSON(w, http.StatusOK, TierList{out})
	return nil
}

func (a api) putTier(w http.ResponseWriter, r *http.Request) error {
	var req PutTierRequest
	if err := decode(w, r, &req); err != nil {
		return err
	}
	if !req.Tier.Valid() {
		return invalidRequest
	}
	team, role, c, err := a.tierScope(r)
	if err != nil {
		return err
	}
	if !c.champions[req.ChampionID] {
		return unknownChampion
	}
	value := appstore.ChampionTier{Team: team, Role: role, ChampionID: req.ChampionID, Tier: req.Tier}
	if err := a.store.PutTier(r.Context(), value); err != nil {
		return err
	}
	writeJSON(w, http.StatusOK, tierView(value))
	return nil
}
