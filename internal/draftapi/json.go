package draftapi

import (
	"bytes"
	"encoding/json"
	"errors"
	"io"
	"mime"
	"net/http"
	"strings"
	"unicode/utf8"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draft"
	"riftconsole/internal/reporting"
)

type problem struct {
	status  int
	Code    string
	Message string
}

func (p problem) Error() string { return p.Code }

var (
	invalidRequest     = problem{400, "invalid_request", "Invalid draft request."}
	unknownCatalogTeam = problem{400, "unknown_catalog_team", "Team not found in the catalog."}
	unknownChampion    = problem{400, "unknown_champion", "Champion not found in the catalog."}
	notFound           = problem{404, "not_found", "Draft resource not found."}
	methodNotAllowed   = problem{405, "method_not_allowed", "Method not allowed."}
	noActiveTurn       = problem{409, "no_active_turn", "No turn to recommend for."}
	bodyTooLarge       = problem{413, "body_too_large", "Draft request body is too large."}
	unsupportedMedia   = problem{415, "unsupported_media_type", "Expected application/json."}
	unavailable        = problem{500, "internal_error", "Draft request could not be completed."}
)

func problemFor(err error) problem {
	var p problem
	if errors.As(err, &p) {
		return p
	}
	for _, entry := range engineProblems {
		if errors.Is(err, entry.err) {
			return entry.problem
		}
	}
	return unavailable
}

var engineProblems = []struct {
	err     error
	problem problem
}{
	{appstore.ErrNotFound, notFound},
	{appstore.ErrInvalid, invalidRequest},
	{appstore.ErrPlanRevisionsUnavailable, problem{503, "plan_revisions_unavailable", "Game plan revisions are not provisioned."}},
	{appstore.ErrStalePlanRevision, problem{409, "stale_revision", "Reload the game plan before retrying."}},
	{reporting.ErrInvalidFilter, problem{400, "invalid_filter", "Invalid recommendation filters."}},
	{draft.ErrInvalidFormat, problem{400, "invalid_format", "Format must be 3 or 5."}},
	{draft.ErrInvalidTeam, problem{400, "invalid_team", "Series teams must be distinct."}},
	{draft.ErrUnknownTeam, problem{400, "team_not_in_series", "Team is not in the series."}},
	{draft.ErrInvalidChampion, problem{400, "invalid_champion", "Use a positive champion ID or zero to skip a ban."}},
	{draft.ErrStaleRevision, problem{409, "stale_revision", "Reload the series before retrying."}},
	{draft.ErrSeriesComplete, problem{409, "series_complete", "The series is complete."}},
	{draft.ErrGameInProgress, problem{409, "game_in_progress", "Finish the current game first."}},
	{draft.ErrNoActiveGame, problem{409, "no_active_game", "No active game."}},
	{draft.ErrDraftComplete, problem{409, "draft_complete", "The draft is complete."}},
	{draft.ErrDraftIncomplete, problem{409, "draft_incomplete", "The draft is incomplete."}},
	{draft.ErrWrongTurn, problem{409, "wrong_turn", "Action does not match the next side and kind."}},
	{draft.ErrChampionUsed, problem{409, "champion_used", "Champion is already picked or banned this game."}},
	{draft.ErrFearless, problem{409, "fearless", "Champion was picked in an earlier game."}},
	{draft.ErrNothingToUndo, problem{409, "nothing_to_undo", "No draft action to undo."}},
}

func decode(w http.ResponseWriter, r *http.Request, dst any) error {
	kind, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if err != nil || kind != "application/json" {
		return unsupportedMedia
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, 16<<10))
	if err != nil {
		return bodyProblem(err)
	}
	d := json.NewDecoder(bytes.NewReader(body))
	d.DisallowUnknownFields()
	if d.Decode(dst) != nil || d.Decode(new(any)) != io.EOF || !utf8.Valid(body) {
		return invalidRequest
	}

	// encoding/json otherwise folds field names, takes the last duplicate, and treats null as absent.
	tokens := json.NewDecoder(bytes.NewReader(body))
	tokens.UseNumber()
	if !unambiguousValue(tokens) {
		return invalidRequest
	}
	return nil
}

func unambiguousValue(d *json.Decoder) bool {
	token, err := d.Token()
	if err != nil || token == nil {
		return false
	}
	switch token {
	case json.Delim('{'):
		var keys []string
		for d.More() {
			token, err := d.Token()
			key, ok := token.(string)
			if err != nil || !ok {
				return false
			}
			for _, prior := range keys {
				if strings.EqualFold(prior, key) {
					return false
				}
			}
			keys = append(keys, key)
			if !unambiguousValue(d) {
				return false
			}
		}
	case json.Delim('['):
		for d.More() {
			if !unambiguousValue(d) {
				return false
			}
		}
	default:
		return true
	}
	_, err = d.Token()
	return err == nil
}

func bodyProblem(err error) problem {
	var tooLarge *http.MaxBytesError
	if errors.As(err, &tooLarge) {
		return bodyTooLarge
	}
	return invalidRequest
}

func writeProblem(w http.ResponseWriter, p problem) {
	writeJSON(w, p.status, Problem{p.Code, p.Message})
}

func writeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}
