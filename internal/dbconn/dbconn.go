// Package dbconn opens PostgreSQL pools without exposing driver diagnostics.
package dbconn

import (
	"context"
	"errors"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

var (
	ErrMissingDSN = errors.New("database connection setting is missing")
	ErrInvalidDSN = errors.New("database connection setting is invalid")
	ErrConnect    = errors.New("database connection failed")
)

const connectTimeout = 5 * time.Second

// Open takes an in-memory DSN and returns a pool only after a successful ping.
// The caller owns the pool and must Close it. Do not log the pool, its config,
// or raw errors returned by subsequent queries.
func Open(ctx context.Context, dsn string) (*pgxpool.Pool, error) {
	if strings.TrimSpace(dsn) == "" {
		return nil, ErrMissingDSN
	}
	config, err := pgxpool.ParseConfig(dsn)
	if err != nil {
		return nil, ErrInvalidDSN
	}
	return openPool(ctx, config)
}

func openPool(ctx context.Context, config *pgxpool.Config) (*pgxpool.Pool, error) {
	if config.ConnConfig.ConnectTimeout <= 0 || config.ConnConfig.ConnectTimeout > connectTimeout {
		config.ConnConfig.ConnectTimeout = connectTimeout
	}
	if ctx.Err() != nil {
		return nil, ErrConnect
	}
	ctx, cancel := context.WithTimeout(ctx, connectTimeout)
	defer cancel()
	pool, err := pgxpool.NewWithConfig(ctx, config)
	if err != nil {
		return nil, ErrInvalidDSN
	}
	if err := pool.Ping(ctx); err != nil {
		pool.Close()
		return nil, ErrConnect
	}
	return pool, nil
}
