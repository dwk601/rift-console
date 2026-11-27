//go:build provision_integration && unix

package main

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"

	"riftconsole/internal/dbconn"
)

func TestProvisionScratch(t *testing.T) {
	socket, db, home := os.Getenv("C9_TEST_SOCKET"), os.Getenv("C9_TEST_DB"), os.Getenv("C9_TEST_HOME")
	if !regexp.MustCompile(`^c9_etl_test_[a-f0-9]{32}$`).MatchString(db) ||
		!filepath.IsAbs(socket) || filepath.Base(socket) != "sock" || !strings.HasPrefix(filepath.Base(filepath.Dir(socket)), "c9-etl-") ||
		!filepath.IsAbs(home) {
		t.Fatal("requires the private scratch fixture")
	}
	for _, path := range []string{filepath.Dir(socket), socket, filepath.Join(socket, ".s.PGSQL.55432")} {
		if info, err := os.Lstat(path); err != nil || info.Mode().Perm() != 0700 || info.Mode()&os.ModeSymlink != 0 {
			t.Fatal("scratch socket must be private")
		}
	}
	t.Setenv("HOME", home)
	verifier, err := dbconn.EnsureRuntimeCredential()
	if err != nil {
		t.Fatal(err)
	}
	sql, err := provisionSQL(verifier)
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "psql", "-XqAt", "--no-password", "--set=ON_ERROR_STOP=1", "--set=VERBOSITY=sqlstate",
		"--username=postgres", "--host="+socket, "--port=55432", "--dbname="+db)
	cmd.Env = []string{"LC_ALL=C"}
	cmd.Stdin = strings.NewReader(sql)
	out, err := cmd.CombinedOutput()
	if err != nil {
		state := regexp.MustCompile(`ERROR:\s+([A-Z0-9]{5})\b`).FindSubmatch(out)
		if len(state) > 1 {
			t.Fatalf("provisioning transaction rejected: SQLSTATE %s", state[1])
		}
		t.Fatal("scratch psql provisioning command failed")
	}
}
