package dbconn

import (
	"context"
	"net/url"
	"os"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const hostedRuntimeRole = "c9_runtime"

// OpenHostedRuntime uses the dedicated hosted connection setting, never the local runtime credential.
func OpenHostedRuntime(ctx context.Context) (*pgxpool.Pool, error) {
	config, err := hostedRuntimeConfig(os.Getenv("C9_HOSTED_POSTGRES_DSN"))
	if err != nil {
		return nil, err
	}
	return openPool(ctx, config)
}

func hostedRuntimeConfig(dsn string) (*pgxpool.Config, error) {
	if strings.TrimSpace(dsn) == "" {
		return nil, ErrMissingDSN
	}
	u, err := url.Parse(dsn)
	if err != nil || (u.Scheme != "postgresql" && u.Scheme != "postgres") ||
		u.Hostname() == "" || strings.Contains(u.Host, ",") || u.Path == "" || u.Path == "/" ||
		u.User == nil || u.User.Username() != hostedRuntimeRole || u.Fragment != "" {
		return nil, ErrInvalidDSN
	}
	if password, _ := u.User.Password(); password == "" {
		return nil, ErrInvalidDSN
	}
	if os.Getenv("PGSERVICE") != "" || os.Getenv("PGOPTIONS") != "" {
		return nil, ErrInvalidDSN
	}
	query, err := url.ParseQuery(u.RawQuery)
	if err != nil {
		return nil, ErrInvalidDSN
	}
	for key := range query {
		switch strings.ToLower(strings.TrimSpace(key)) {
		case "host", "port", "user", "password", "database", "dbname", "service", "servicefile", "passfile",
			"role", "session_authorization", "options":
			return nil, ErrInvalidDSN
		}
	}
	if u.Port() == "" {
		// Pin the PostgreSQL default rather than inheriting PGPORT.
		u.Host = strings.TrimSuffix(u.Host, ":") + ":5432"
	}
	config, err := pgxpool.ParseConfig(u.String())
	if err != nil || config.ConnConfig.User != hostedRuntimeRole {
		return nil, ErrInvalidDSN
	}
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		results, err := conn.PgConn().Exec(ctx, `SELECT current_user, session_user`).ReadAll()
		if err != nil || len(results) != 1 || len(results[0].Rows) != 1 {
			return ErrConnect
		}
		identity := results[0].Rows[0]
		if len(identity) != 2 || string(identity[0]) != hostedRuntimeRole || string(identity[1]) != hostedRuntimeRole {
			return ErrConnect
		}
		return nil
	}
	return config, nil
}
