//go:build appstore_integration && unix

package appstore_test

import (
	"context"
	"crypto/sha256"
	"errors"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"reflect"
	"slices"
	"strings"
	"syscall"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"

	"riftconsole/internal/appstore"
	"riftconsole/internal/dbconn"
	"riftconsole/internal/draft"
)

func scratchPostgres(t *testing.T) (*pgxpool.Pool, string) {
	t.Helper()
	initdb, err := exec.LookPath("initdb")
	if err != nil {
		t.Fatal("local initdb is required")
	}
	postgres, err := exec.LookPath("postgres")
	if err != nil {
		t.Fatal("local postgres is required")
	}
	if os.Geteuid() == 0 {
		t.Fatal("scratch PostgreSQL must run as a non-root user")
	}

	root, err := os.MkdirTemp("", "as-")
	if err != nil {
		t.Fatal("create private scratch directory")
	}
	safeToRemove := true
	t.Cleanup(func() {
		if !safeToRemove {
			t.Errorf("scratch path retained: %s", root)
			return
		}
		if err := os.RemoveAll(root); err != nil {
			t.Fatal("remove owned scratch directory")
		}
		if _, err := os.Lstat(root); !os.IsNotExist(err) {
			t.Fatal("scratch directory is not absent")
		}
		t.Log("scratch path absent after cleanup")
	})
	canonical, err := filepath.EvalSymlinks(root)
	if err != nil {
		t.Fatal("resolve scratch directory")
	}
	data, socket := filepath.Join(canonical, "db"), filepath.Join(canonical, "s")
	const suffix = "65521"
	addr := filepath.Join(socket, ".s.PGSQL."+suffix)
	// Unix socket addresses can hold at most 103 path bytes on macOS.
	if len(addr) > 103 || strings.ContainsAny(socket, ",\"'\\ \t\r\n") {
		t.Fatal("scratch socket needs a short, unambiguous TMPDIR")
	}
	if err := os.Mkdir(socket, 0700); err != nil {
		t.Fatal("create private scratch socket directory")
	}
	localEnv := []string{"HOME=" + canonical, "TMPDIR=" + canonical, "LC_ALL=C"}
	initCtx, cancelInit := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancelInit()
	init := exec.CommandContext(initCtx, initdb, "-D", data, "-U", "appstore_scratch",
		"--auth-local=trust", "--auth-host=reject", "--no-instructions", "--no-sync", "--encoding=UTF8")
	init.Env = localEnv
	if err := init.Run(); err != nil {
		t.Fatal("initialize scratch PostgreSQL")
	}
	server := exec.Command(postgres, "-D", data, "-h", "", "-k", socket, "-p", suffix,
		"-c", "unix_socket_permissions=0700", "-c", "logging_collector=off")
	server.Env = localEnv
	if err := server.Start(); err != nil {
		t.Fatal("launch scratch PostgreSQL")
	}
	t.Logf("owned scratch server PID %d at %s", server.Process.Pid, root)
	safeToRemove = false
	done := make(chan struct{})
	go func() {
		_ = server.Wait()
		close(done)
	}()
	t.Cleanup(func() {
		_ = server.Process.Signal(syscall.SIGINT)
		select {
		case <-done:
		case <-time.After(10 * time.Second):
			_ = server.Process.Signal(syscall.SIGQUIT)
			select {
			case <-done:
				t.Error("scratch PostgreSQL needed immediate shutdown")
			case <-time.After(5 * time.Second):
				t.Error("could not stop owned scratch PostgreSQL")
				return
			}
		}
		safeToRemove = true
		t.Log("scratch server stopped and reaped")
	})

	// Prevent service lookup or session options from ambient libpq settings.
	t.Setenv("PGSERVICE", "")
	t.Setenv("PGOPTIONS", "")
	dsn := url.URL{Scheme: "postgres", User: url.UserPassword("appstore_scratch", ""), Path: "/postgres",
		RawQuery: url.Values{"host": {socket}, "port": {suffix}, "sslmode": {"disable"},
			"passfile": {filepath.Join(canonical, "no-password-file")}, "connect_timeout": {"1"},
			"target_session_attrs": {"any"}, "pool_max_conns": {"4"}}.Encode()}
	ready, cancelReady := context.WithTimeout(t.Context(), 12*time.Second)
	defer cancelReady()
	tick := time.NewTicker(50 * time.Millisecond)
	defer tick.Stop()
	for {
		if info, err := os.Lstat(addr); err == nil {
			if info.Mode()&os.ModeSocket == 0 || info.Mode().Perm() != 0700 {
				t.Fatal("unexpected scratch socket type or permissions")
			}
			pool, err := dbconn.Open(ready, dsn.String())
			if err == nil {
				t.Cleanup(pool.Close)
				var isolated bool
				err := pool.QueryRow(ready, `SELECT inet_server_addr() IS NULL
					AND current_setting('listen_addresses') = ''
					AND current_setting('unix_socket_directories') = $1
					AND current_setting('data_directory') = $2`, socket, data).Scan(&isolated)
				if err != nil || !isolated {
					t.Fatal("connection did not verify as private socket-only scratch PostgreSQL")
				}
				return pool, dsn.String()
			}
		}
		select {
		case <-done:
			t.Fatal("scratch PostgreSQL exited before connection")
		case <-ready.Done():
			t.Fatal("reviewed helper could not connect to scratch PostgreSQL")
		case <-tick.C:
		}
	}
}

func migrateApp(ctx context.Context, pool *pgxpool.Pool) error {
	sql, err := appstore.MigrationSQL()
	if err != nil {
		return err
	}
	return pgx.BeginTxFunc(ctx, pool, pgx.TxOptions{IsoLevel: pgx.ReadCommitted}, func(tx pgx.Tx) error {
		_, err := tx.Exec(ctx, sql)
		return err
	})
}

func TestAppstorePostgreSQLExactTierUpgrade(t *testing.T) {
	pool, _ := scratchPostgres(t)
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	if _, err := pool.Exec(ctx, `CREATE SCHEMA app;
		CREATE TABLE app.schema_migrations (version integer PRIMARY KEY CHECK (version > 0),
			digest bytea NOT NULL CHECK (octet_length(digest) = 32))`); err != nil {
		t.Fatal("provision legacy app migration ledger")
	}
	initial, err := os.ReadFile("migrations/001_initial.sql")
	if err != nil {
		t.Fatal("read the initial app migration")
	}
	if _, err := pool.Exec(ctx, string(initial)); err != nil {
		t.Fatal("apply the initial app migration")
	}
	digest := sha256.Sum256(initial)
	if _, err := pool.Exec(ctx, `INSERT INTO app.schema_migrations (version, digest) VALUES (1, $1)`, digest[:]); err != nil {
		t.Fatal("record the initial app migration")
	}
	if _, err := pool.Exec(ctx, `INSERT INTO app.champion_tiers (team_key, role, champion_id, tier)
		VALUES ('scratch-a', 'top', 5, 'A'), ('scratch-a', 'top', 7, 'C'), ('scratch-b', 'mid', 5, 'D')`); err != nil {
		t.Fatal("seed supported and legacy tier choices")
	}
	store := appstore.New(pool)
	var pgErr *pgconn.PgError
	if err := migrateApp(ctx, pool); !errors.As(err, &pgErr) || pgErr.Code != "23514" || pgErr.ConstraintName != "champion_tiers_tier_exact_check" {
		t.Fatalf("migration did not fail closed on legacy tiers: %v", err)
	}
	var unchanged bool
	if err := pool.QueryRow(ctx, `SELECT
		(SELECT array_agg(tier ORDER BY tier COLLATE "C") = ARRAY['A','C','D'] FROM app.champion_tiers)
		AND (SELECT array_agg(version) = ARRAY[1] FROM app.schema_migrations)`).Scan(&unchanged); err != nil || !unchanged {
		t.Fatal("rejected migration changed the tiers or ledger")
	}
	if rows, err := store.ListTiers(ctx, "scratch-a", appstore.Top); !errors.Is(err, appstore.ErrTierData) || len(rows) != 0 {
		t.Fatal("unsupported stored tier leaked through the Go store")
	}
	if _, err := pool.Exec(ctx, `UPDATE app.champion_tiers SET tier = 'B' WHERE tier = 'C';
		UPDATE app.champion_tiers SET tier = 'S' WHERE tier = 'D'`); err != nil {
		t.Fatal("record explicit replacement choices in the test fixture")
	}
	if err := migrateApp(ctx, pool); err != nil {
		t.Fatalf("upgrade after explicit tier choices: %v", err)
	}
	want := []appstore.ChampionTier{
		{Team: "scratch-a", Role: appstore.Top, ChampionID: 5, Tier: appstore.TierA},
		{Team: "scratch-a", Role: appstore.Top, ChampionID: 7, Tier: appstore.TierB},
	}
	if got, err := store.ListTiers(ctx, "scratch-a", appstore.Top); err != nil || !slices.Equal(got, want) {
		t.Fatalf("upgrade did not preserve explicit choices: %v", err)
	}
}

func TestAppstorePostgreSQL(t *testing.T) {
	pool, dsn := scratchPostgres(t)
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	if _, err := pool.Exec(ctx, `CREATE SCHEMA app`); err != nil {
		t.Fatal("provision app schema in scratch database")
	}
	store := appstore.New(pool)
	if err := migrateApp(ctx, pool); err != nil {
		t.Fatalf("migrate app schema: %v", err)
	}
	var onlyAppFKs bool
	if err := pool.QueryRow(ctx, `SELECT count(*) > 0 AND bool_and(target.relnamespace = source.relnamespace)
		FROM pg_constraint con JOIN pg_class source ON con.conrelid = source.oid
		JOIN pg_class target ON con.confrelid = target.oid
		WHERE con.contype = 'f' AND source.relnamespace = 'app'::regnamespace`).Scan(&onlyAppFKs); err != nil || !onlyAppFKs {
		t.Fatal("expected only app-internal foreign keys")
	}
	created, err := store.CreateSeries(ctx, draft.Bo3, "scratch-a", "scratch-b")
	if err != nil || created.ID <= 0 || created.State.Revision() != 0 {
		t.Fatalf("create series at revision zero: %v", err)
	}

	t.Run("competing_writes_and_replay", func(t *testing.T) {
		start := appstore.Command{Kind: appstore.StartGame, Team: "scratch-b"}
		ready, results := make(chan struct{}), make(chan error, 2)
		for range 2 {
			go func() {
				<-ready
				_, err := store.ApplyCommand(ctx, created.ID, 0, start)
				results <- err
			}()
		}
		close(ready)
		wins, stale := 0, 0
		for range 2 {
			switch err := <-results; {
			case err == nil:
				wins++
			case errors.Is(err, draft.ErrStaleRevision):
				stale++
			default:
				t.Fatalf("competing revision write: %v", err)
			}
		}
		if wins != 1 || stale != 1 {
			t.Fatalf("same revision: %d writes committed, %d rejected as stale", wins, stale)
		}
		wrongSide := appstore.Command{Kind: appstore.ApplyAction, Action: draft.Action{Side: draft.Red, Kind: draft.Ban}}
		if _, err := store.ApplyCommand(ctx, created.ID, 1, wrongSide); !errors.Is(err, draft.ErrWrongTurn) {
			t.Fatalf("wrong turn wasn't rejected: %v", err)
		}
		ban := appstore.Command{Kind: appstore.ApplyAction, Action: draft.Action{Side: draft.Blue, Kind: draft.Ban}}
		undo := appstore.Command{Kind: appstore.UndoAction}
		for i, command := range []appstore.Command{ban, undo} {
			result, err := store.ApplyCommand(ctx, created.ID, draft.Revision(i+1), command)
			if err != nil || result.State.Revision() != draft.Revision(i+2) {
				t.Fatalf("append validated command at revision %d: %v", i+2, err)
			}
		}

		freshPool, err := dbconn.Open(ctx, dsn)
		if err != nil {
			t.Fatalf("reopen scratch store: %v", err)
		}
		t.Cleanup(freshPool.Close)
		type loggedCommand struct {
			Revision                    int64
			Kind, TeamKey, Side, Action string
			ChampionID                  int64
		}
		rows, err := freshPool.Query(ctx, `SELECT revision, kind, team_key, side, action, champion_id
			FROM app.series_commands WHERE series_id = $1 ORDER BY revision`, created.ID)
		if err != nil {
			t.Fatalf("query persisted commands: %v", err)
		}
		want := []loggedCommand{
			{1, "start_game", "scratch-b", "", "", 0},
			{2, "apply", "", "blue", "ban", 0},
			{3, "undo", "", "", "", 0},
		}
		if got, err := pgx.CollectRows(rows, pgx.RowToStructByPos[loggedCommand]); err != nil || !slices.Equal(got, want) {
			t.Fatalf("persisted commands = %+v, want %+v: %v", got, want, err)
		}
		replayed, err := appstore.New(freshPool).GetSeries(ctx, created.ID)
		games := replayed.State.Games()
		if err != nil || replayed.State.Revision() != 3 || len(games) != 1 || games[0].BlueTeam != "scratch-b" || len(games[0].Actions) != 0 {
			t.Fatalf("replayed series did not reflect undo: %v", err)
		}
	})

	t.Run("plans_and_triple_key_tiers", func(t *testing.T) {
		choices := []draft.Action{{Side: draft.Red, Kind: draft.Pick, ChampionID: 7}, {Side: draft.Blue, Kind: draft.Ban, ChampionID: 5}}
		plan, err := store.CreatePlan(ctx, created.ID, slices.Clone(choices))
		if err != nil || plan.ID <= 0 {
			t.Fatalf("create ordered coach plan: %v", err)
		}
		want := appstore.CoachPlan{ID: plan.ID, SeriesID: created.ID, Choices: choices}
		if got, err := store.ListPlans(ctx, created.ID); err != nil || !reflect.DeepEqual(got, []appstore.CoachPlan{want}) {
			t.Fatalf("list ordered coach plans: %v", err)
		}
		if _, err := store.CreatePlan(ctx, created.ID+1, choices); !errors.Is(err, appstore.ErrNotFound) {
			t.Fatalf("coach plan linked to missing series: %v", err)
		}
		a := appstore.ChampionTier{Team: "scratch-a", Role: appstore.Top, ChampionID: 5, Tier: appstore.TierS}
		role := appstore.ChampionTier{Team: a.Team, Role: appstore.Mid, ChampionID: 5, Tier: appstore.TierPractice}
		team := appstore.ChampionTier{Team: "scratch-b", Role: a.Role, ChampionID: 5, Tier: appstore.TierB}
		champion := appstore.ChampionTier{Team: a.Team, Role: a.Role, ChampionID: 7, Tier: appstore.TierPractice}
		updated := a
		updated.Tier = appstore.TierA
		for _, tier := range []appstore.ChampionTier{a, role, team, champion, updated} {
			if err := store.PutTier(ctx, tier); err != nil {
				t.Fatalf("save champion tier: %v", err)
			}
		}
		for _, label := range []appstore.Tier{"C", "D", "practice", "Practice ", ""} {
			invalid := updated
			invalid.Tier = label
			if err := store.PutTier(ctx, invalid); !errors.Is(err, appstore.ErrInvalid) {
				t.Fatal("Go store did not reject an unsupported tier label")
			}
		}
		for _, want := range [][]appstore.ChampionTier{{updated, champion}, {role}, {team}} {
			got, err := store.ListTiers(ctx, want[0].Team, want[0].Role)
			if err != nil || !slices.Equal(got, want) {
				t.Fatalf("tier upsert changed a different team, role, or champion: %v", err)
			}
		}
	})

	t.Run("database_constraints", func(t *testing.T) {
		for _, tc := range []struct {
			name, code, sql string
		}{
			{"reused revision", "23505", `INSERT INTO app.series_commands
				(series_id, revision, kind, team_key, side, action, champion_id) VALUES ($1, 1, 'undo', '', '', '', 0)`},
			{"empty pick", "23514", `INSERT INTO app.series_commands
				(series_id, revision, kind, team_key, side, action, champion_id) VALUES ($1, 4, 'apply', '', 'blue', 'pick', 0)`},
			{"orphan plan", "23503", `INSERT INTO app.coach_plans (series_id) VALUES (-$1::bigint)`},
		} {
			_, err := pool.Exec(ctx, tc.sql, created.ID)
			var pgErr *pgconn.PgError
			if !errors.As(err, &pgErr) || pgErr.Code != tc.code {
				t.Errorf("SQL constraint did not reject %s", tc.name)
			}
		}
		for _, label := range []string{"C", "D", "practice", "Practice ", ""} {
			_, err := pool.Exec(ctx, `INSERT INTO app.champion_tiers (team_key, role, champion_id, tier)
				VALUES ('scratch-a', 'jungle', 5, $1)`, label)
			var pgErr *pgconn.PgError
			if !errors.As(err, &pgErr) || pgErr.Code != "23514" {
				t.Error("SQL constraint did not reject an unsupported tier label")
			}
		}
	})

	t.Run("idempotent_migration_and_drift", func(t *testing.T) {
		if err := migrateApp(ctx, pool); err != nil {
			t.Fatalf("repeat app migration with existing data: %v", err)
		}
		want := []appstore.SeriesSummary{{ID: created.ID, Format: draft.Bo3, TeamA: "scratch-a", TeamB: "scratch-b", Revision: 3}}
		if got, err := store.ListSeries(ctx); err != nil || !slices.Equal(got, want) {
			t.Fatalf("series summary did not survive migration: %v", err)
		}
		tag, err := pool.Exec(ctx, `UPDATE app.schema_migrations SET digest = decode(repeat('00', 32), 'hex') WHERE version = 1`)
		if err != nil || tag.RowsAffected() != 1 {
			t.Fatal("could not introduce checksum drift in scratch ledger")
		}
		var pgErr *pgconn.PgError
		if err := migrateApp(ctx, pool); !errors.As(err, &pgErr) || pgErr.Code != "P9001" {
			t.Fatalf("migration did not reject checksum drift: %v", err)
		}
	})
}
