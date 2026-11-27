package main

import (
	"os/exec"
	"strings"
	"testing"
)

func TestGoDependencyBoundary(t *testing.T) {
	cmd := exec.CommandContext(t.Context(), "go", "list", "-deps", "-test", "-f", "{{.ImportPath}}", "./...")
	cmd.Dir = "../.."
	out, err := cmd.Output()
	if err != nil {
		t.Fatalf("inspect resolved Go imports: %v", err)
	}
	for _, pkg := range strings.Fields(string(out)) {
		path := strings.ToLower(pkg)
		if strings.Contains(path, "duckdb") || strings.Contains(path, "parquet") {
			t.Errorf("%s: Go app data must come from PostgreSQL via internal/dbconn, not DuckDB or Parquet", pkg)
		}
	}
}
