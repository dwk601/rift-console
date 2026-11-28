//go:build unix

package main

import (
	"context"
	"fmt"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

const (
	judgeBrowserUser     = "browser-fixture"
	judgeBrowserPassword = "synthetic browser:fixture"
)

func TestJudgeBrowser(t *testing.T) {
	if os.Getenv("C9_JUDGE_BROWSER") != "1" {
		t.Skip("set C9_JUDGE_BROWSER=1 with web dependencies and Python Playwright Chromium installed")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 2*time.Minute)
	defer cancel()
	web, err := filepath.Abs("../../web")
	if err != nil {
		t.Fatal(err)
	}
	dist := t.TempDir()
	build := exec.CommandContext(ctx, "npm", "run", "build", "--", "--outDir", dist)
	build.Dir = web
	build.Env = append(os.Environ(), "VITE_DEMO_FEATURES=true")
	if out, err := build.CombinedOutput(); err != nil {
		t.Fatalf("build the real SPA (run npm --prefix web ci first): %v\n%s", err, out)
	}
	files := os.DirFS(dist)
	var assets []string
	for _, pattern := range []string{"assets/*.js", "assets/*.css"} {
		paths, err := fs.Glob(files, pattern)
		if err != nil || len(paths) == 0 {
			t.Fatalf("no built assets match %s: %v", pattern, err)
		}
		assets = append(assets, paths...)
	}

	t.Setenv("C9_BASIC_AUTH_USER", judgeBrowserUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", judgeBrowserPassword)
	srv := httptest.NewUnstartedServer(nil)
	t.Cleanup(srv.Close)
	origin := "https://" + srv.Listener.Addr().String()
	gate, err := loadHostedConfig(origin)
	if err != nil {
		t.Fatal(err)
	}
	gate.cutoff = time.Now().Add(time.Hour)
	production := newHandler(nil, files, nil, gate)
	synthetic := gate.protect(http.HandlerFunc(judgeBrowserAPI))
	srv.Config.Handler = http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		switch r.URL.Path {
		case "/api/v1/catalog", "/api/v1/draft/series", "/api/v1/league", "/api/v1/macro", "/api/v1/rosters":
			synthetic.ServeHTTP(w, r)
		default:
			production.ServeHTTP(w, r)
		}
	})
	srv.StartTLS()
	args := append([]string{filepath.Join(web, "tests", "judge_browser_test.py"), origin}, assets...)
	python := os.Getenv("C9_JUDGE_BROWSER_PYTHON")
	if python == "" {
		python = "python3"
	}
	browser := exec.CommandContext(ctx, python, args...)
	browser.Env = append(os.Environ(), "C9_JUDGE_FIXTURE_USER="+judgeBrowserUser, "C9_JUDGE_FIXTURE_PASSWORD="+judgeBrowserPassword)
	out, err := browser.CombinedOutput()
	if err != nil {
		t.Fatalf("local TLS Chromium browser checks: %v\n%s", err, out)
	}
	t.Log(strings.TrimSpace(string(out)))
}

func judgeBrowserAPI(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet || !sameOriginRequest(r, "https://"+r.Host) {
		http.Error(w, "Unexpected synthetic API request.", http.StatusBadRequest)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	switch r.URL.Path {
	case "/api/v1/catalog":
		fmt.Fprint(w, `{"teams":[{"key":"fixture-team","name":"Fixture Team","hasLck":true}],"stages":[],"patches":[],"champions":[]}`)
	case "/api/v1/draft/series":
		fmt.Fprint(w, `{"series":[]}`)
	case "/api/v1/league":
		fmt.Fprint(w, `{"cohort":{"filters":{},"games":0},"draft":{"rolePicks":[],"bans":[]},"series":[],"seriesRecords":[]}`)
	case "/api/v1/macro":
		fmt.Fprint(w, `{"cohort":{"filters":{},"games":0},"gridCoverage":{"measuredGames":0,"cohortGames":0},"oeCoverage":{"measuredGames":0,"cohortGames":0},"snapshots":[],"kills":[],"objectives":[],"structures":{"coverage":{"measuredGames":0,"cohortGames":0},"events":[],"control":[]}}`)
	case "/api/v1/rosters":
		fmt.Fprint(w, `{"cohort":{"filters":{},"games":0},"roles":[],"players":[]}`)
	}
}
