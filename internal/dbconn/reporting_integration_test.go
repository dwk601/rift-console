//go:build provision_integration && unix

package dbconn

import (
	"context"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"testing"
	"time"

	"riftconsole/internal/reporting"
)

func TestScratchReporting(t *testing.T) {
	socket, db := os.Getenv("C9_TEST_SOCKET"), os.Getenv("C9_TEST_DB")
	root := filepath.Dir(socket)
	if !regexp.MustCompile(`^c9_etl_test_[0-9a-f]{32}$`).MatchString(db) ||
		!regexp.MustCompile(`^(/[a-zA-Z0-9_.-]+)*/c9-etl-[a-zA-Z0-9_]+/sock$`).MatchString(socket) {
		t.Fatal("requires the private scratch fixture")
	}
	canonical, err := filepath.EvalSymlinks(socket)
	if err != nil || canonical != socket {
		t.Fatal("scratch socket must be canonical")
	}
	for path, mode := range map[string]os.FileMode{
		root: os.ModeDir | 0700, socket: os.ModeDir | 0700,
		filepath.Join(socket, ".s.PGSQL.55432"): os.ModeSocket | 0700,
	} {
		if info, err := os.Lstat(path); err != nil || !private(info, mode) {
			t.Fatal("scratch socket must be private")
		}
	}
	t.Setenv("HOME", root)
	ctx, cancel := context.WithTimeout(t.Context(), 15*time.Second)
	defer cancel()
	pool, err := openRuntime(ctx, socket, db)
	if err != nil {
		t.Fatal(err)
	}
	defer pool.Close()
	var local bool
	if pool.QueryRow(ctx, "SELECT inet_server_addr() IS NULL").Scan(&local) != nil || !local {
		t.Fatal("connection is not on the private scratch socket")
	}

	reports := reporting.New(pool)
	catalog, err := reports.Catalog(ctx)
	if err != nil || catalog.LatestDomesticStage != "Practice Stage" {
		t.Fatalf("catalog did not report the practice stage: %v", err)
	}
	filters := reporting.Filters{TeamKey: "team-key", Patch: "15.1"}
	league, err := reports.League(ctx, reporting.LeagueRequest{Filters: filters})
	if err != nil || league.Cohort.Games != 1 || len(league.Series) != 1 ||
		len(league.Draft.RolePicks) != 1 || league.Draft.RolePicks[0].ChampionID != 23 {
		t.Fatalf("league did not report the practice series and pick: %v", err)
	}
	roster, err := reports.Rosters(ctx, filters)
	if err != nil || len(roster.Roles) != 1 || roster.Roles[0].Handle != "Practice" || len(roster.Players) != 1 {
		t.Fatalf("roster did not report the practice player: %v", err)
	}
	player := roster.Players[0]
	if player.Handle != "Practice" || player.Games != 1 || player.MeasuredGames != 1 || player.KDA == nil ||
		player.KDA.Kills != 4 || player.KDA.Deaths != 2 || player.KDA.Assists != 7 || player.KDA.Ratio == nil || *player.KDA.Ratio != 5.5 ||
		!slices.Equal(player.Champions, []reporting.PlayedChampion{{ChampionID: 23, Wins: reporting.Frequency{N: 1, Total: 1}}}) {
		t.Fatalf("roster did not report the expected canonical champion and complete game: %+v", player)
	}
	wantGRID := 0
	if os.Getenv("C9_TEST_WITH_GRID") == "1" {
		wantGRID = 1
	}
	macro, err := reports.Macro(ctx, reporting.Filters{TeamKey: filters.TeamKey, Season: 2026})
	if err != nil || macro.Cohort.Games != wantGRID+1 || macro.OE.MeasuredGames != 1 || macro.GRID.MeasuredGames != wantGRID ||
		len(macro.Snapshots) != 4 || macro.Snapshots[0].Gold.N != 1 {
		t.Fatalf("macro did not report snapshots and expected GRID coverage (%d): %v", wantGRID, err)
	}
	structures := macro.Structures
	if structures.Coverage != macro.GRID {
		t.Fatal("structure evidence did not match the synthetic clean-game coverage")
	}
	if wantGRID == 0 {
		if len(structures.Events) != 0 || structures.Control[0].Credit.Total != 0 {
			t.Fatal("structure evidence remained in the no-GRID layout")
		}
		return
	}
	if len(structures.Events) != 4 {
		t.Fatal("expected only structures from the clean synthetic game")
	}
	for i, want := range []struct {
		clock float64
		kind  string
		side  reporting.Side
		team  string
	}{{480, "tower", reporting.Red, "team-key"}, {720, "fortifier", reporting.Blue, "practice-opponent"}, {900, "tower", reporting.Red, "team-key"}} {
		event := structures.Events[i]
		if event.GameID != "synthetic-first" || event.Type != want.kind || event.ClockSeconds == nil || *event.ClockSeconds != want.clock ||
			event.StructureSide == nil || *event.StructureSide != want.side || event.CreditedTeamKey == nil || *event.CreditedTeamKey != want.team {
			t.Fatalf("structure event %d did not match the canonical synthetic timeline", i)
		}
	}
	unknown := structures.Events[3]
	if unknown.GameID != "synthetic-first" || unknown.Type != "base" || unknown.ClockSeconds != nil ||
		unknown.CreditedTeamKey != nil || unknown.StructureSide == nil || *unknown.StructureSide != reporting.Red {
		t.Fatal("unresolved credit was not retained as unknown independently of the structure side")
	}
	if structures.Control[0].Credit != (reporting.Frequency{N: 2, Total: 2}) || structures.Control[1].Credit != (reporting.Frequency{Total: 1}) ||
		structures.Control[2] != (reporting.StructureControl{Type: "base", Uncredited: 1}) {
		t.Fatal("structure control did not count credits for both participants")
	}
}
