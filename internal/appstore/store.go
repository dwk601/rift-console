package appstore

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"time"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"

	"riftconsole/internal/draft"
)

var (
	ErrNotFound = errors.New("appstore: not found")
	ErrInvalid  = errors.New("appstore: invalid input")
	ErrDatabase = errors.New("appstore: database operation failed")
	ErrHistory  = errors.New("appstore: inconsistent draft history")
)

type Store struct {
	db *pgxpool.Pool
}

// New uses a caller-owned pool opened by dbconn.
func New(db *pgxpool.Pool) *Store { return &Store{db: db} }

func transact[T any](ctx context.Context, db *pgxpool.Pool, options pgx.TxOptions, fn func(pgx.Tx) (T, error)) (T, error) {
	var zero T
	tx, err := db.BeginTx(ctx, options)
	if err != nil {
		return zero, dbError(ctx, "begin", err)
	}
	defer func() {
		cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 5*time.Second)
		defer cancel()
		_ = tx.Rollback(cleanup)
	}()
	value, err := fn(tx)
	if err != nil {
		return zero, err
	}
	if err := tx.Commit(ctx); err != nil {
		return zero, dbError(ctx, "commit", err)
	}
	return value, nil
}

func dbError(ctx context.Context, operation string, err error) error {
	if ctx.Err() != nil {
		return ctx.Err()
	}
	if errors.Is(err, pgx.ErrNoRows) {
		return ErrNotFound
	}
	return fmt.Errorf("%w: %s", ErrDatabase, operation)
}

func collect[T any](ctx context.Context, operation string, rows pgx.Rows, err error) ([]T, error) {
	if err == nil {
		var result []T
		result, err = pgx.CollectRows(rows, pgx.RowToStructByPos[T])
		if err == nil {
			return result, nil
		}
	}
	return nil, dbError(ctx, operation, err)
}

func validTeam(team draft.TeamKey) bool {
	key := string(team)
	return key != "" && key == strings.TrimSpace(key) && utf8.ValidString(key) && !strings.ContainsRune(key, 0)
}
