package draftapi

import (
	"context"
	"net/http"
	"path"
	"strconv"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/reporting"
)

const Prefix = "/api/v1/draft/"

type store interface {
	CreateSeries(context.Context, draft.Format, draft.TeamKey, draft.TeamKey) (appstore.SavedSeries, error)
	ListSeries(context.Context) ([]appstore.SeriesSummary, error)
	GetSeries(context.Context, appstore.SeriesID) (appstore.SavedSeries, error)
	ApplyCommand(context.Context, appstore.SeriesID, draft.Revision, appstore.Command) (appstore.SavedSeries, error)
	CreatePlan(context.Context, appstore.SeriesID, []draft.Action) (appstore.CoachPlan, error)
	ListPlans(context.Context, appstore.SeriesID) ([]appstore.CoachPlan, error)
	PlanRevisionsAvailable(context.Context) (bool, error)
	CreateGamePlan(context.Context, appstore.SeriesID, int, appstore.GamePlan) (appstore.CoachPlan, error)
	ListPlanRevisions(context.Context, appstore.PlanGame) ([]appstore.GamePlanRevision, error)
	AppendPlanRevision(context.Context, appstore.PlanGame, int64, appstore.GamePlan) (appstore.GamePlanRevision, error)
	PutTier(context.Context, appstore.ChampionTier) error
	ListTiers(context.Context, draft.TeamKey, appstore.Role) ([]appstore.ChampionTier, error)
}

type reports interface {
	Catalog(context.Context) (reporting.Catalog, error)
	Recommendations(context.Context, reporting.RecommendationRequest) (reporting.RecommendationReport, error)
	Matchups(context.Context, reporting.MatchupRequest) (reporting.MatchupReport, error)
}

var (
	_ store   = (*appstore.Store)(nil)
	_ reports = (*reporting.Service)(nil)
)

type api struct {
	store   store
	reports reports
}

// New serves full paths under Prefix. Mount it behind the server's local API access boundary.
func New(s store, reports reports) http.Handler {
	a := api{s, reports}
	m := http.NewServeMux()
	series := Prefix + "series"
	item := series + "/{seriesID}"
	m.HandleFunc(series, methods(http.MethodGet, a.listSeries, http.MethodPost, a.createSeries))
	m.HandleFunc(item, methods(http.MethodGet, a.getSeries, "", nil))
	m.HandleFunc(item+"/commands", methods(http.MethodPost, a.applyCommand, "", nil))
	m.HandleFunc(item+"/simulate", methods(http.MethodPost, a.simulate, "", nil))
	m.HandleFunc(item+"/recommendations", queryMethods(http.MethodGet, a.recommendations, "", nil))
	m.HandleFunc(item+"/matchups", queryMethods(http.MethodGet, a.matchups, "", nil))
	m.HandleFunc(item+"/plans", methods(http.MethodGet, a.listPlans, http.MethodPost, a.createPlan))
	m.HandleFunc(item+"/plans/{planID}/games/{gameNumber}/revisions", methods(http.MethodGet, a.listPlanRevisions, http.MethodPost, a.appendPlanRevision))
	m.HandleFunc(Prefix+"teams/{teamKey}/tiers/{role}", methods(http.MethodGet, a.listTiers, http.MethodPut, a.putTier))
	m.HandleFunc("/", func(w http.ResponseWriter, _ *http.Request) { writeProblem(w, notFound) })
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Cache-Control", "no-store")
		if p := r.URL.EscapedPath(); path.Clean(p) != p {
			writeProblem(w, notFound)
			return
		}
		m.ServeHTTP(w, r)
	})
}

type endpoint func(http.ResponseWriter, *http.Request) error

func methods(first string, f endpoint, second string, g endpoint) http.HandlerFunc {
	return queryMethods(first, noQuery(f), second, noQuery(g))
}

func noQuery(f endpoint) endpoint {
	if f == nil {
		return nil
	}
	return func(w http.ResponseWriter, r *http.Request) error {
		if r.URL.RawQuery != "" {
			return invalidRequest
		}
		return f(w, r)
	}
}

func queryMethods(first string, f endpoint, second string, g endpoint) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		var err error
		switch {
		case r.Method == first:
			err = f(w, r)
		case g != nil && r.Method == second:
			err = g(w, r)
		default:
			allow := first
			if second != "" {
				allow += ", " + second
			}
			w.Header().Set("Allow", allow)
			err = methodNotAllowed
		}
		if err != nil {
			writeProblem(w, problemFor(err))
		}
	}
}

func seriesID(r *http.Request) (appstore.SeriesID, error) {
	id, err := strconv.ParseInt(r.PathValue("seriesID"), 10, 64)
	if err != nil || id <= 0 {
		return 0, invalidRequest
	}
	return appstore.SeriesID(id), nil
}

func (a api) savedSeries(r *http.Request) (appstore.SavedSeries, error) {
	id, err := seriesID(r)
	if err != nil {
		return appstore.SavedSeries{}, err
	}
	return a.store.GetSeries(r.Context(), id)
}

func (a api) currentSeries(r *http.Request, expected draft.Revision) (appstore.SavedSeries, error) {
	saved, err := a.savedSeries(r)
	if err == nil && saved.State.Revision() != expected {
		return appstore.SavedSeries{}, draft.ErrStaleRevision
	}
	return saved, err
}

type catalog struct {
	teams     map[draft.TeamKey]bool
	champions map[draft.ChampionID]bool
}

func (a api) catalog(ctx context.Context) (catalog, error) {
	data, err := a.reports.Catalog(ctx)
	if err != nil {
		return catalog{}, err
	}
	out := catalog{make(map[draft.TeamKey]bool, len(data.Teams)), make(map[draft.ChampionID]bool, len(data.Champions))}
	for _, team := range data.Teams {
		out.teams[draft.TeamKey(team.Key)] = true
	}
	for _, c := range data.Champions {
		if id := draft.ChampionID(c.ID); id > 0 && int(id) == c.ID {
			out.champions[id] = true
		}
	}
	return out, nil
}

func (c catalog) checkTeams(teams ...draft.TeamKey) error {
	for _, team := range teams {
		if team == "" || !c.teams[team] {
			return unknownCatalogTeam
		}
	}
	return nil
}

func (c catalog) checkAction(action draft.Action) error {
	if c.champions[action.ChampionID] || (action.ChampionID == 0 && action.Kind == draft.Ban) {
		return nil
	}
	if action.ChampionID <= 0 {
		return draft.ErrInvalidChampion
	}
	return unknownChampion
}

func (a api) catalogForSeries(ctx context.Context, saved appstore.SavedSeries) (catalog, error) {
	c, err := a.catalog(ctx)
	if err != nil {
		return catalog{}, err
	}
	teams := saved.State.Teams()
	return c, c.checkTeams(teams[:]...)
}
