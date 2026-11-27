package reporting

import (
	"context"
	"embed"
	"errors"
	"fmt"
	"regexp"
	"time"

	"github.com/jackc/pgx/v5"
)

//go:embed sql/*.sql
var queries embed.FS

var ErrInvalidFilter = errors.New("invalid reporting filter")

type Side string

const (
	Blue Side = "blue"
	Red  Side = "red"
)

type Competition string

const (
	Domestic      Competition = "domestic"
	International Competition = "international"
)

type Filters struct {
	Competition Competition `json:"competition,omitempty"`
	Season      int         `json:"season,omitempty"`
	Stage       string      `json:"stage,omitempty"`
	Patch       string      `json:"patch,omitempty"`
	TeamKey     string      `json:"teamKey,omitempty"`
	OpponentKey string      `json:"opponentKey,omitempty"`
	Side        Side        `json:"side,omitempty"`
	Last10      bool        `json:"last10,omitempty"`
}

type Cohort struct {
	Filters       Filters `json:"filters"`
	ResolvedStage string  `json:"resolvedStage,omitempty"`
	Games         int     `json:"games"`
}

type game struct {
	ID          string
	Side        Side
	TeamKey     string
	OpponentKey string
}

type beginner interface {
	BeginTx(context.Context, pgx.TxOptions) (pgx.Tx, error)
}

type Service struct {
	db beginner
}

func New(db beginner) *Service {
	return &Service{db: db}
}

func readReport[T any](ctx context.Context, s *Service, read func(pgx.Tx) (T, error)) (T, error) {
	var zero T
	tx, err := s.db.BeginTx(ctx, pgx.TxOptions{IsoLevel: pgx.ReadCommitted, AccessMode: pgx.ReadOnly})
	if err != nil {
		return zero, reportError(ctx, "begin", err)
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()
	// ETL reloads use TRUNCATE and can replace the optional GRID relations under this lock.
	if _, err := tx.Exec(ctx, `select pg_catalog.pg_advisory_xact_lock_shared(pg_catalog.hashtext('c9data.etl.prepare_reload'), 1)`); err != nil {
		return zero, reportError(ctx, "lock", err)
	}
	result, err := read(tx)
	if err != nil {
		return zero, err
	}
	if err := tx.Commit(ctx); err != nil {
		return zero, reportError(ctx, "commit", err)
	}
	return result, nil
}

func reportError(ctx context.Context, operation string, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	var serverError interface{ SQLState() string }
	if errors.As(err, &serverError) {
		return fmt.Errorf("reporting %s failed (SQLSTATE %s)", operation, serverError.SQLState())
	}
	return fmt.Errorf("reporting %s failed", operation)
}

func selectRows[T any](ctx context.Context, tx pgx.Tx, operation, sql string, args ...any) ([]T, error) {
	// Do not cache plans across ETL layout changes, including removal of GRID relations.
	rows, err := tx.Query(ctx, sql, append([]any{pgx.QueryExecModeExec}, args...)...)
	if err == nil {
		var result []T
		result, err = pgx.CollectRows(rows, pgx.RowToStructByPos[T])
		if err == nil {
			return result, nil
		}
	}
	return nil, reportError(ctx, operation, err)
}

func sqlFile(name string) string {
	data, err := queries.ReadFile("sql/" + name + ".sql")
	if err != nil {
		panic(err)
	}
	return string(data)
}

var canonicalPatch = regexp.MustCompile(`^(0|[1-9]|1[0-9]|[3-9][0-9])\.(0|[1-9][0-9]*)$`)

func (f Filters) validate() error {
	if f.Competition != "" && f.Competition != Domestic && f.Competition != International {
		return fmt.Errorf("%w: competition must be domestic or international", ErrInvalidFilter)
	}
	if f.Season < 0 || (f.Patch != "" && !canonicalPatch.MatchString(f.Patch)) {
		return fmt.Errorf("%w: expected a season year and canonical patch", ErrInvalidFilter)
	}
	if f.Side != "" && f.Side != Blue && f.Side != Red {
		return fmt.Errorf("%w: side must be blue or red", ErrInvalidFilter)
	}
	if f.TeamKey != "" && f.TeamKey == f.OpponentKey {
		return fmt.Errorf("%w: team and opponent must differ", ErrInvalidFilter)
	}
	return nil
}

func (s *Service) Cohort(ctx context.Context, f Filters) (Cohort, error) {
	if err := f.validate(); err != nil {
		return Cohort{}, err
	}
	return readReport(ctx, s, func(tx pgx.Tx) (Cohort, error) {
		cohort, _, err := selectCohort(ctx, tx, f)
		return cohort, err
	})
}

func selectCohort(ctx context.Context, tx pgx.Tx, f Filters) (Cohort, []game, error) {
	cohort := Cohort{Filters: f, ResolvedStage: f.Stage}
	if cohort.Filters.Competition == "" {
		cohort.Filters.Competition = Domestic
	}
	if cohort.Filters.Competition == Domestic && f.Season == 0 && f.Stage == "" && f.Patch == "" {
		stages, err := selectRows[Stage](ctx, tx, "latest domestic stage", stagesSQL+` limit 1`, true)
		if err != nil || len(stages) == 0 {
			return cohort, nil, err
		}
		cohort.ResolvedStage = stages[0].Key
	}
	games, err := selectRows[game](ctx, tx, "cohort", sqlFile("cohort"),
		cohort.Filters.Competition == Domestic, f.Season, cohort.ResolvedStage, f.Patch,
		f.TeamKey, f.OpponentKey, string(f.Side), f.Last10)
	ids := make(map[string]struct{}, len(games))
	for _, g := range games {
		ids[g.ID] = struct{}{}
	}
	cohort.Games = len(ids)
	return cohort, games, err
}

func gameArgs(games []game) ([]string, []string) {
	ids, sides := make([]string, len(games)), make([]string, len(games))
	for i, g := range games {
		ids[i], sides[i] = g.ID, string(g.Side)
	}
	return ids, sides
}
