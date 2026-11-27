package reportapi

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/url"
	"strconv"

	"riftconsole/internal/reporting"
)

const (
	catalogPath = "/api/v1/catalog"
	macroPath   = "/api/v1/macro"
	leaguePath  = "/api/v1/league"
	rostersPath = "/api/v1/rosters"
	h2hPath     = "/api/v1/h2h"
)

type reports interface {
	Catalog(context.Context) (reporting.Catalog, error)
	Macro(context.Context, reporting.Filters) (reporting.MacroReport, error)
	League(context.Context, reporting.LeagueRequest) (reporting.LeagueReport, error)
	Rosters(context.Context, reporting.Filters) (reporting.RosterReport, error)
}

type h2hReporter interface {
	H2H(context.Context, reporting.Filters) (reporting.H2HReport, error)
}

// New returns the standalone read-only report API backed by a reporting service.
func New(service reports) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.Header().Set("Cache-Control", "no-store")

		path := r.URL.Path
		switch path {
		case catalogPath, macroPath, leaguePath, rostersPath, h2hPath:
		default:
			writeError(w, http.StatusNotFound, notFound, "Report not found.")
			return
		}
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", http.MethodGet)
			writeError(w, http.StatusMethodNotAllowed, methodNotAllowed, "Only GET is allowed.")
			return
		}
		req, err := parseQuery(r.URL.RawQuery, path)
		if err != nil {
			writeError(w, http.StatusBadRequest, invalidQuery, err.Error())
			return
		}

		var report any
		ctx := r.Context()
		switch path {
		case catalogPath:
			report, err = service.Catalog(ctx)
		case macroPath:
			report, err = service.Macro(ctx, req.Filters)
		case leaguePath:
			report, err = service.League(ctx, req)
		case rostersPath:
			report, err = service.Rosters(ctx, req.Filters)
		case h2hPath:
			h2h, ok := service.(h2hReporter)
			if !ok {
				writeUnavailable(w)
				return
			}
			report, err = h2h.H2H(ctx, req.Filters)
		}
		if errors.Is(err, reporting.ErrInvalidFilter) {
			writeError(w, http.StatusBadRequest, invalidFilter, "Invalid report filters.")
			return
		}
		if err != nil {
			writeUnavailable(w)
			return
		}
		body, err := json.Marshal(report)
		if err != nil {
			writeUnavailable(w)
			return
		}
		_, _ = w.Write(body)
	})
}

func parseQuery(raw, path string) (reporting.LeagueRequest, error) {
	var req reporting.LeagueRequest
	values, err := url.ParseQuery(raw)
	if err != nil {
		return req, errors.New("Malformed query string.")
	}
	if path == catalogPath && len(values) != 0 {
		return req, errors.New("Catalog does not accept query parameters.")
	}
	f := &req.Filters
	for key, parts := range values {
		if len(parts) != 1 {
			return req, errors.New("Query parameters must not be repeated.")
		}
		value := parts[0]
		switch key {
		case "teamKey":
			f.TeamKey = value
		case "opponentKey":
			f.OpponentKey = value
		case "stage":
			f.Stage = value
		case "competition":
			f.Competition = reporting.Competition(value)
		case "patch":
			f.Patch = value
		case "side":
			f.Side = reporting.Side(value)
		case "season":
			f.Season, err = strconv.Atoi(value)
			if err != nil {
				return req, errors.New("season must be an integer.")
			}
		case "last10":
			f.Last10, err = strconv.ParseBool(value)
			if err != nil {
				return req, errors.New("last10 must be a boolean.")
			}
		case "comparePatch":
			if path != leaguePath {
				return req, errors.New("Unsupported query parameter.")
			}
			req.ComparePatch = value
		default:
			return req, errors.New("Unsupported query parameter.")
		}
	}
	return req, nil
}

type errorCode string

const (
	invalidQuery     errorCode = "invalid_query"
	invalidFilter    errorCode = "invalid_filter"
	notFound         errorCode = "not_found"
	methodNotAllowed errorCode = "method_not_allowed"
	internalError    errorCode = "internal_error"
)

type errorResponse struct {
	Code    errorCode `json:"code"`
	Message string    `json:"message"`
}

func writeError(w http.ResponseWriter, status int, code errorCode, message string) {
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(errorResponse{Code: code, Message: message})
}

func writeUnavailable(w http.ResponseWriter) {
	writeError(w, http.StatusInternalServerError, internalError, "Report unavailable.")
}
