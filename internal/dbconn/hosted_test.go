package dbconn_test

import (
	"context"
	"fmt"
	"testing"

	"riftconsole/internal/dbconn"
)

func TestHostedConnectionSetting(t *testing.T) {
	ctx, cancel := context.WithCancel(t.Context())
	cancel() // Even valid configuration must not dial.
	t.Setenv("HOME", "")
	t.Setenv("PGPASSWORD", "synthetic-ambient-value")
	const password = "synthetic-hosted-value"
	dsn := func(role, host string) string {
		return fmt.Sprintf("postgresql://%s:%s@%s/game", role, password, host)
	}
	fixture := dsn("c9_runtime", "db.example.invalid") + "?sslmode=disable"
	for _, tc := range []struct {
		name, connection, service, options string
		want                               error
	}{
		{name: "missing", want: dbconn.ErrMissingDSN},
		{name: "malformed", connection: "postgresql://c9_runtime:synthetic%zz@db.example.invalid/game", want: dbconn.ErrInvalidDSN},
		{name: "no password fallback", connection: "postgresql://c9_runtime@db.example.invalid/game", want: dbconn.ErrInvalidDSN},
		{name: "no host fallback", connection: dsn("c9_runtime", ""), want: dbconn.ErrInvalidDSN},
		{name: "no service in URL", connection: fixture + "&service=synthetic", want: dbconn.ErrInvalidDSN},
		{name: "no ambient service", connection: fixture, service: "synthetic", want: dbconn.ErrInvalidDSN},
		{name: "wrong login role", connection: dsn("other_role", "db.example.invalid") + "?sslmode=disable", want: dbconn.ErrInvalidDSN},
		{name: "no query username override", connection: fixture + "&user=other_role", want: dbconn.ErrInvalidDSN},
		{name: "no direct role", connection: fixture + "&role=other_role", want: dbconn.ErrInvalidDSN},
		{name: "no encoded session authorization", connection: fixture + "&Session%5FAuthorization=other_role", want: dbconn.ErrInvalidDSN},
		{name: "no URL startup options", connection: fixture + "&options=-c%20role%3Dother_role", want: dbconn.ErrInvalidDSN},
		{name: "no ambient startup options", connection: fixture, options: "-c role=other_role", want: dbconn.ErrInvalidDSN},
		{name: "complete", connection: fixture, want: dbconn.ErrConnect},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("C9_HOSTED_POSTGRES_DSN", tc.connection)
			t.Setenv("PGSERVICE", tc.service)
			t.Setenv("PGOPTIONS", tc.options)
			pool, err := dbconn.OpenHostedRuntime(ctx)
			if pool != nil {
				pool.Close()
				t.Fatal("unexpected pool")
			}
			if err != tc.want {
				t.Fatalf("expected only the safe sentinel %q", tc.want)
			}
		})
	}
}
