package dbconn_test

import (
	"bytes"
	"context"
	"fmt"
	"io"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"riftconsole/internal/dbconn"
)

func TestConnectionDiagnostics(t *testing.T) {
	if os.Getenv("RIFT_TEST_CONNECTION_CHILD") != "" {
		dsn, err := io.ReadAll(os.Stdin)
		if err != nil {
			t.Fatal("read synthetic connection input")
		}
		pool, err := dbconn.Open(context.Background(), string(dsn))
		if pool != nil {
			pool.Close()
			t.Fatal("unexpected pool")
		}
		fmt.Fprintf(os.Stderr, "%v\n%+v\n%#v\n", err, err, err)
		return
	}

	const canary = "synthetic-connection-canary"
	// No listener or TCP endpoint: even a real dial can only fail on this private path.
	endpoint := &url.URL{Scheme: "postgresql", RawQuery: (url.Values{
		"host":     {filepath.Join(t.TempDir(), canary)},
		"user":     {canary},
		"dbname":   {canary},
		"password": {canary},
		"sslmode":  {"disable"},
	}).Encode()}
	for _, tc := range []struct {
		name, dsn, want string
	}{
		{"blank", " \t", "database connection setting is missing"},
		{"invalid", "postgresql://" + canary + ":%zz@invalid.example/invalid", "database connection setting is invalid"},
		{"unreachable", endpoint.String(), "database connection failed"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			cmd := exec.Command(os.Args[0], "-test.run=^TestConnectionDiagnostics$")
			cmd.Env = []string{"RIFT_TEST_CONNECTION_CHILD=1"}
			cmd.Stdin = strings.NewReader(tc.dsn)
			var stderr bytes.Buffer
			cmd.Stderr = &stderr
			stdout, err := cmd.Output()
			if strings.Contains(string(stdout), canary) || strings.Contains(stderr.String(), canary) {
				t.Fatal("synthetic connection detail appeared in process output")
			}
			if err != nil || strings.TrimSpace(string(stdout)) != "PASS" || !strings.HasPrefix(stderr.String(), tc.want+"\n"+tc.want+"\n") {
				t.Fatalf("unexpected diagnostic: %v; stdout=%q stderr=%q", err, stdout, stderr.String())
			}
		})
	}
}
