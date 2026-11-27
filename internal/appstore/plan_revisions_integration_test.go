//go:build appstore_integration && unix

package appstore_test

import (
	"context"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"riftconsole/bootstrap"
	"riftconsole/internal/appstore"
	"riftconsole/internal/dbconn"
	"riftconsole/internal/draftapi"
	"riftconsole/internal/reporting"
)

type planCatalog struct{ *reporting.Service }

func (planCatalog) Catalog(context.Context) (reporting.Catalog, error) {
	return reporting.Catalog{
		Teams:     []reporting.Team{{Key: "scratch-a"}, {Key: "scratch-b"}},
		Champions: []reporting.Champion{{ID: 901}, {ID: 902}, {ID: 903}, {ID: 904}},
	}, nil
}

func planCall(handler http.Handler, method, path, body string) *httptest.ResponseRecorder {
	r := httptest.NewRequest(method, path, strings.NewReader(body))
	r.Header.Set("Content-Type", "application/json")
	w := httptest.NewRecorder()
	handler.ServeHTTP(w, r)
	return w
}

func expectPlanResponse(t *testing.T, w *httptest.ResponseRecorder, status int, dst any) {
	t.Helper()
	if w.Code != status || (dst != nil && json.Unmarshal(w.Body.Bytes(), dst) != nil) {
		t.Fatalf("HTTP status %d, want %d and a valid response: %s", w.Code, status, w.Body.String())
	}
}

func expectPlanProblem(t *testing.T, w *httptest.ResponseRecorder, status int, code string) {
	t.Helper()
	var problem draftapi.Problem
	expectPlanResponse(t, w, status, &problem)
	if problem.Code != code {
		t.Fatalf("problem code %q, want %q", problem.Code, code)
	}
}

func installPlanStoreV2(t *testing.T, ctx context.Context, admin *pgxpool.Pool) {
	t.Helper()
	tx, err := admin.Begin(ctx)
	if err != nil {
		t.Fatal("begin legacy plan fixture")
	}
	defer func() { _ = tx.Rollback(ctx) }()
	if _, err := tx.Exec(ctx, `CREATE ROLE c9_app NOLOGIN;
		CREATE ROLE c9_runtime LOGIN NOINHERIT;
		CREATE SCHEMA app AUTHORIZATION c9_app;
		CREATE SCHEMA dataset;
		CREATE SCHEMA c9_target;
		CREATE FUNCTION c9_target.grant_runtime_dataset_select() RETURNS void LANGUAGE sql AS 'SELECT';
		SET LOCAL ROLE c9_app;
		CREATE TABLE app.schema_migrations (version integer PRIMARY KEY CHECK (version > 0),
			digest bytea NOT NULL CHECK (octet_length(digest) = 32));
		CREATE TABLE app.private_fixture (id integer);`); err != nil {
		t.Fatal("provision legacy app roles, schema and ledger")
	}
	for i, file := range []string{"001_initial.sql", "002_exact_tiers.sql"} {
		sql, err := os.ReadFile("migrations/" + file)
		if err != nil {
			t.Fatal("read legacy migration")
		}
		if _, err := tx.Exec(ctx, string(sql)); err != nil {
			t.Fatal("install legacy migration")
		}
		digest := sha256.Sum256(sql)
		if _, err := tx.Exec(ctx, `INSERT INTO app.schema_migrations (version, digest) VALUES ($1, $2)`, i+1, digest[:]); err != nil {
			t.Fatal("record legacy migration")
		}
	}
	if _, err := tx.Exec(ctx, `GRANT USAGE ON SCHEMA app TO c9_runtime;
		GRANT SELECT, INSERT ON app.series, app.coach_plans, app.coach_plan_choices, app.champion_tiers TO c9_runtime;
		GRANT SELECT ON app.series_commands TO c9_runtime;
		GRANT UPDATE (tier) ON app.champion_tiers TO c9_runtime`); err != nil {
		t.Fatal("install fixture grants for legacy routes")
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal("commit legacy plan fixture")
	}
}

func runtimePlanAPI(t *testing.T, ctx context.Context, scratchDSN string) http.Handler {
	t.Helper()
	dsn, err := url.Parse(scratchDSN)
	if err != nil {
		t.Fatal("parse private scratch connection")
	}
	dsn.User = url.User("c9_runtime")
	pool, err := dbconn.Open(ctx, dsn.String())
	if err != nil {
		t.Fatal("open private runtime session")
	}
	t.Cleanup(pool.Close)
	return draftapi.New(appstore.New(pool), planCatalog{})
}

func provisionPlanRevisions(t *testing.T, ctx context.Context, admin *pgxpool.Pool) {
	t.Helper()
	tx, err := admin.Begin(ctx)
	if err != nil {
		t.Fatal("begin explicit owner migration")
	}
	defer func() { _ = tx.Rollback(ctx) }()
	sql, err := appstore.MigrationSQL()
	if err != nil {
		t.Fatal("compose owner migration")
	}
	if _, err := tx.Exec(ctx, `SET LOCAL ROLE c9_app;`+sql+`RESET ROLE;`); err != nil {
		t.Fatal("migrate legacy app as c9_app")
	}
	var ungranted bool
	if err := tx.QueryRow(ctx, `SELECT NOT has_any_column_privilege('c9_runtime', 'app.coach_plan_game_revisions', 'SELECT,INSERT')`).Scan(&ungranted); err != nil || !ungranted {
		t.Fatal("owner migration itself granted runtime access")
	}
	if _, err := tx.Exec(ctx, bootstrap.AppRuntimeGrants); err != nil {
		t.Fatal("apply production app runtime grants")
	}
	if err := tx.Commit(ctx); err != nil {
		t.Fatal("commit explicit provisioning")
	}

	var exact bool
	if err := admin.QueryRow(ctx, `SELECT c.relowner = 'c9_app'::regrole
		AND c.relacl IS NULL
		AND (SELECT array_agg(a.attname::text ORDER BY a.attnum) = ARRAY[
			'plan_id','game_number','revision','side','priority_bans','first_pick_target','flex_picks','win_condition','status']
			AND bool_and((SELECT count(*) = 2 AND bool_and(grantee = 'c9_runtime'::regrole AND NOT is_grantable
				AND privilege_type IN ('SELECT','INSERT')) FROM aclexplode(a.attacl)))
			FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped)
		AND NOT has_any_column_privilege('c9_runtime', 'app.private_fixture', 'SELECT,INSERT,UPDATE,REFERENCES')
		AND NOT has_any_column_privilege('c9_runtime', 'app.schema_migrations', 'SELECT,INSERT,UPDATE,REFERENCES')
		FROM pg_class c WHERE c.oid = 'app.coach_plan_game_revisions'::regclass`).Scan(&exact); err != nil || !exact {
		t.Fatal("expected c9_app ownership and exactly the named runtime column grants")
	}
}

func TestPlanRevisionsPostgreSQL(t *testing.T) {
	admin, dsn := scratchPostgres(t)
	ctx, cancel := context.WithTimeout(t.Context(), 30*time.Second)
	defer cancel()
	installPlanStoreV2(t, ctx, admin)
	h := runtimePlanAPI(t, ctx, dsn)

	const series = draftapi.Prefix + "series"
	var created draftapi.Board
	expectPlanResponse(t, planCall(h, "POST", series, `{"format":3,"teams":["scratch-a","scratch-b"]}`), 201, &created)
	plans := fmt.Sprintf("%s/%d/plans", series, created.SeriesID)
	const legacy = `{"choices":[{"side":"red","kind":"pick","championId":903},{"side":"blue","kind":"ban","championId":902}]}`
	const snapshot = `"side":"blue","priorityBans":[903,902],"firstPickTarget":901,"flexPicks":[904],"winCondition":"Control river","status":"draft"`
	const newPlan = `{"game":{"gameNumber":2,` + snapshot + `}}`
	const appendFirst = `{"expectedRevision":0,` + snapshot + `}`
	const tier = draftapi.Prefix + "teams/scratch-a/tiers/mid"
	var oldPlan draftapi.CoachPlan
	expectPlanResponse(t, planCall(h, "POST", plans, legacy), 201, &oldPlan)
	oldGame := fmt.Sprintf("%s/%d/games/2/revisions", plans, oldPlan.PlanID)

	t.Run("unmigrated", func(t *testing.T) {
		expectPlanProblem(t, planCall(h, "GET", oldGame, ""), 503, "plan_revisions_unavailable")
		expectPlanProblem(t, planCall(h, "POST", oldGame, appendFirst), 503, "plan_revisions_unavailable")
		expectPlanProblem(t, planCall(h, "POST", plans, newPlan), 503, "plan_revisions_unavailable")
		var listing draftapi.PlanList
		expectPlanResponse(t, planCall(h, "GET", plans, ""), 200, &listing)
		if listing.GameRevisionsAvailable || !reflect.DeepEqual(listing.Plans, []draftapi.CoachPlan{oldPlan}) || len(oldPlan.Choices) != 2 {
			t.Fatal("unmigrated revision calls changed legacy plans or appeared available")
		}
		expectPlanResponse(t, planCall(h, "PUT", tier, `{"championId":903,"tier":"Practice"}`), 200, nil)
		var got draftapi.TierList
		expectPlanResponse(t, planCall(h, "GET", tier, ""), 200, &got)
		if len(got.Tiers) != 1 || got.Tiers[0].Tier != appstore.TierPractice {
			t.Fatal("legacy tier write did not round-trip without revision support")
		}
		var legacyOnly bool
		if err := admin.QueryRow(ctx, `SELECT to_regclass('app.coach_plan_game_revisions') IS NULL
			AND (SELECT array_agg(version ORDER BY version) = ARRAY[1,2] FROM app.schema_migrations)`).Scan(&legacyOnly); err != nil || !legacyOnly {
			t.Fatal("runtime attempted implicit provisioning")
		}
	})

	provisionPlanRevisions(t, ctx, admin)
	var empty draftapi.PlanRevisionList
	expectPlanResponse(t, planCall(h, "GET", oldGame, ""), 200, &empty)
	if empty.Revisions == nil || len(empty.Revisions) != 0 {
		t.Fatal("legacy choices were fabricated into game revisions")
	}
	expectPlanResponse(t, planCall(h, "POST", oldGame, appendFirst), 201, nil)
	var newBoard draftapi.CoachPlan
	response := planCall(h, "POST", plans, newPlan)
	expectPlanResponse(t, response, 201, &newBoard)
	game := fmt.Sprintf("%s/%d/games/2/revisions", plans, newBoard.PlanID)
	if newBoard.PlanID <= oldPlan.PlanID || newBoard.Choices == nil || len(newBoard.Choices) != 0 || response.Header().Get("Location") != game {
		t.Fatal("created game plan has phantom choices or incorrect identity")
	}
	var listing draftapi.PlanList
	expectPlanResponse(t, planCall(h, "GET", plans, ""), 200, &listing)
	if !listing.GameRevisionsAvailable || !reflect.DeepEqual(listing.Plans, []draftapi.CoachPlan{newBoard, oldPlan}) {
		t.Fatal("upgraded plans changed legacy IDs or choices or lost the new plan")
	}

	t.Run("validation", func(t *testing.T) {
		expectPlanProblem(t, planCall(h, "GET", strings.Replace(game, plans, series+"/999/plans", 1), ""), 404, "not_found")
		expectPlanProblem(t, planCall(h, "GET", strings.Replace(game, "/games/2/", "/games/4/", 1), ""), 400, "invalid_request")
		expectPlanProblem(t, planCall(h, "POST", plans, strings.Replace(newPlan, `"gameNumber":2`, `"gameNumber":4`, 1)), 400, "invalid_request")
		for _, tc := range []struct{ old, new, code string }{
			{`"expectedRevision":0,`, "", "invalid_request"},
			{`"expectedRevision":0`, `"expectedRevision":-1`, "invalid_request"},
			{`"side":"blue"`, `"side":"other"`, "invalid_request"},
			{`[903,902]`, `[903,903]`, "invalid_request"},
			{`[903,902]`, `[901,902,903,904,905,906]`, "invalid_request"},
			{`[904]`, `null`, "invalid_request"},
			{`[904]`, `[999]`, "unknown_champion"},
			{`"firstPickTarget":901`, `"firstPickTarget":0`, "invalid_request"},
			{`"status":"draft"`, `"status":"bogus"`, "invalid_request"},
			{`Control river`, strings.Repeat("é", 501), "invalid_request"},
		} {
			expectPlanProblem(t, planCall(h, "POST", game, strings.Replace(appendFirst, tc.old, tc.new, 1)), 400, tc.code)
		}
		expectPlanProblem(t, planCall(h, "POST", game, strings.Replace(appendFirst, `"expectedRevision":0`, `"expectedRevision":9`, 1)), 409, "stale_revision")
	})

	t.Run("append_and_read_back", func(t *testing.T) {
		expectPlanProblem(t, planCall(h, "POST", game, appendFirst), 409, "stale_revision")
		ready, results := make(chan struct{}), make(chan *httptest.ResponseRecorder, 2)
		for _, note := range []string{"Safe scaling", "Pressure bot"} {
			go func() {
				<-ready
				results <- planCall(h, "POST", game, fmt.Sprintf(`{"expectedRevision":1,"side":"red","priorityBans":[],"flexPicks":[],"winCondition":%q,"status":"ready"}`, note))
			}()
		}
		close(ready)
		var winner appstore.GamePlanRevision
		wins := 0
		for range 2 {
			res := <-results
			if res.Code == 201 {
				expectPlanResponse(t, res, 201, &winner)
				wins++
			} else {
				expectPlanProblem(t, res, 409, "stale_revision")
			}
		}
		if wins != 1 || winner.Revision != 2 {
			t.Fatal("concurrent appends did not commit exactly one revision 2")
		}

		fresh := runtimePlanAPI(t, ctx, dsn)
		var history draftapi.PlanRevisionList
		expectPlanResponse(t, planCall(fresh, "GET", game, ""), 200, &history)
		var initial appstore.GamePlanRevision
		if err := json.Unmarshal([]byte(`{"revision":1,`+snapshot+`}`), &initial); err != nil {
			t.Fatal("decode expected initial revision")
		}
		if history.PlanID != newBoard.PlanID || history.GameNumber != 2 || !reflect.DeepEqual(history.Revisions, []appstore.GamePlanRevision{winner, initial}) {
			t.Fatalf("fresh session did not observe both stored snapshots: %+v", history)
		}
		expectPlanResponse(t, planCall(fresh, "GET", oldGame, ""), 200, &history)
		if history.PlanID != oldPlan.PlanID || !reflect.DeepEqual(history.Revisions, []appstore.GamePlanRevision{initial}) {
			t.Fatal("appending to the new plan changed the legacy plan's history")
		}
		expectPlanResponse(t, planCall(fresh, "GET", strings.Replace(game, "/games/2/", "/games/1/", 1), ""), 200, &history)
		if history.GameNumber != 1 || history.Revisions == nil || len(history.Revisions) != 0 {
			t.Fatal("game 2 revision leaked into game 1")
		}
		var board draftapi.Board
		expectPlanResponse(t, planCall(fresh, "GET", fmt.Sprintf("%s/%d", series, created.SeriesID), ""), 200, &board)
		if !reflect.DeepEqual(board, created) {
			t.Fatal("plan writes changed the live draft board")
		}
	})
}
