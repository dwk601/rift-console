package reporting_test

import (
	"context"
	"errors"
	"fmt"
	"reflect"
	"slices"
	"testing"
	"time"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"riftconsole/internal/reporting"
)

type result struct {
	args []any
	rows [][]any
}

type database struct {
	pgx.Tx
	t       *testing.T
	results []result
}

func service(t *testing.T, results ...result) *reporting.Service {
	t.Helper()
	db := &database{t: t, results: results}
	t.Cleanup(func() {
		if len(db.results) != 0 {
			t.Errorf("%d synthetic result sets not read", len(db.results))
		}
	})
	return reporting.New(db)
}

func (d *database) BeginTx(_ context.Context, opts pgx.TxOptions) (pgx.Tx, error) {
	if opts.AccessMode != pgx.ReadOnly {
		d.t.Fatal("report did not use a read-only transaction")
	}
	return d, nil
}

func (*database) Commit(context.Context) error   { return nil }
func (*database) Rollback(context.Context) error { return nil }
func (*database) Exec(context.Context, string, ...any) (pgconn.CommandTag, error) {
	return pgconn.CommandTag{}, nil
}

func (d *database) Query(_ context.Context, _ string, args ...any) (pgx.Rows, error) {
	d.t.Helper()
	if len(d.results) == 0 {
		d.t.Fatalf("unexpected query, args %v", args)
	}
	if len(args) == 0 || args[0] != pgx.QueryExecModeExec {
		d.t.Fatal("report query used a cached query mode")
	}
	r := d.results[0]
	d.results = d.results[1:]
	if !slices.EqualFunc(args[1:], r.args, reflect.DeepEqual) {
		d.t.Fatalf("query args = %v, want %v", args[1:], r.args)
	}
	return &rows{data: r.rows}, nil
}

type rows struct {
	pgx.Rows
	data    [][]any
	current []any
}

func (*rows) Close()              {}
func (*rows) Err() error          { return nil }
func (*rows) RawValues() [][]byte { return nil }
func (r *rows) Next() bool {
	if len(r.data) == 0 {
		return false
	}
	r.current = r.data[0]
	r.data = r.data[1:]
	return true
}

func (r *rows) Scan(dest ...any) error {
	if len(dest) != len(r.current) {
		return fmt.Errorf("scan has %d columns, fixture has %d", len(dest), len(r.current))
	}
	for i, dst := range dest {
		target := reflect.ValueOf(dst).Elem()
		if target.Kind() == reflect.Pointer {
			if r.current[i] == nil {
				target.SetZero()
				continue
			}
			target.Set(reflect.New(target.Type().Elem()))
			target = target.Elem()
		}
		target.Set(reflect.ValueOf(r.current[i]).Convert(target.Type()))
	}
	return nil
}

func TestCohortUsesLatestDomesticAndNeverWidens(t *testing.T) {
	latest := result{[]any{true}, [][]any{{"stage-z", "Stage Z", 2026, true, time.Unix(2, 0)}}}
	f := reporting.Filters{TeamKey: "alpha", OpponentKey: "beta", Side: reporting.Red, Last10: true}
	s := service(t, latest, result{[]any{true, 0, "stage-z", "", "alpha", "beta", "red", true}, nil})
	c, err := s.Cohort(context.Background(), f)
	if err != nil || c.Games != 0 || c.ResolvedStage != "stage-z" || c.Filters.Competition != reporting.Domestic {
		t.Fatalf("default cohort = %+v, error %v", c, err)
	}

	explicit := reporting.Filters{Competition: reporting.Domestic, TeamKey: "alpha"}
	s = service(t, latest, result{[]any{true, 0, "stage-z", "", "alpha", "", "", false}, nil})
	c, err = s.Cohort(context.Background(), explicit)
	if err != nil || c.ResolvedStage != "stage-z" || c.Filters.Competition != reporting.Domestic {
		t.Fatalf("explicit domestic cohort = %+v, error %v", c, err)
	}

	f.Competition, f.Season, f.Stage, f.Patch = reporting.International, 2025, "stage-a", "15.8"
	s = service(t, result{[]any{false, 2025, "stage-a", "15.8", "alpha", "beta", "red", true}, [][]any{{"game-a", "red", "alpha", "beta"}}})
	c, err = s.Cohort(context.Background(), f)
	if err != nil || c.Games != 1 || c.ResolvedStage != "stage-a" || c.Filters != f {
		t.Fatalf("explicit cohort = %+v, error %v", c, err)
	}

	f.Side = "any"
	if _, err := service(t).Cohort(context.Background(), f); !errors.Is(err, reporting.ErrInvalidFilter) {
		t.Fatalf("invalid side produced %v", err)
	}
}

func TestCatalogIdentifiesLatestDomesticEvenWithNewerInternational(t *testing.T) {
	s := service(t,
		result{nil, [][]any{{"alpha", "Team Alpha", true}}},
		result{[]any{false}, [][]any{{"stage-international", "International", 2026, false, time.Unix(3, 0)}, {"stage-domestic", "Domestic", 2026, true, time.Unix(2, 0)}}},
		result{nil, [][]any{{"15.12"}, {"15.9"}}},
		result{nil, [][]any{{7, "Champion Seven"}}},
	)
	out, err := s.Catalog(context.Background())
	if err != nil || out.LatestDomesticStage != "stage-domestic" || !slices.Equal(out.Patches, []string{"15.12", "15.9"}) || out.Champions[0].ID != 7 || out.Teams[0].Key != "alpha" {
		t.Fatalf("catalog = %+v, error %v", out, err)
	}
}

func TestMacroPreservesMeasuredZerosAndReadsGRIDAvailabilityAgain(t *testing.T) {
	cohort := result{[]any{true, 2025, "", "", "alpha", "", "", false}, [][]any{{"game-a", "blue", "alpha", "beta"}, {"game-b", "red", "alpha", "beta"}}}
	ids := []string{"game-a", "game-b"}
	snapshots := result{[]any{ids, []string{"blue", "red"}}, [][]any{
		{10, 1, 0.0, 1, -120.0, 1, nil, 0},
		{15, 1, -340.0, 1, nil, 0, nil, 0},
		{20, 1, nil, 0, nil, 0, nil, 0},
		{25, 1, nil, 0, nil, 0, nil, 0},
	}}
	s := service(t, cohort, snapshots, result{nil, [][]any{{true}}}, result{[]any{ids}, [][]any{{2}}},
		result{[]any{ids, "alpha"}, [][]any{{"game-a", 180.0, nil, "alpha", nil, nil, 0.0, 32.0}}},
		result{[]any{ids}, [][]any{{"game-a", "beta", "slay", "slayVoidGrub", 360.0, nil, nil}}},
		result{[]any{ids}, [][]any{
			{"game-a", 480.0, "tower", "red", "alpha"},
			{"game-a", 720.0, "tower", "blue", "beta"},
			{"game-a", 900.0, "fortifier", "blue", "beta"},
			{"game-a", nil, "base", nil, nil},
		}},
		cohort, snapshots, result{nil, [][]any{{false}}},
	)
	f := reporting.Filters{TeamKey: "alpha", Season: 2025}
	out, err := s.Macro(context.Background(), f)
	if err != nil {
		t.Fatal(err)
	}
	if out.GRID != (reporting.Coverage{MeasuredGames: 2, CohortGames: 2}) || out.OE != (reporting.Coverage{MeasuredGames: 1, CohortGames: 2}) {
		t.Fatalf("coverage = GRID %+v, OE %+v", out.GRID, out.OE)
	}
	if len(out.Snapshots) != 4 || out.Snapshots[0].Gold.Value == nil || *out.Snapshots[0].Gold.Value != 0 || out.Snapshots[0].Gold.N != 1 || out.Snapshots[0].CS.Value != nil || out.Snapshots[0].CS.N != 0 {
		t.Fatalf("snapshots lost distinction between zero and missing: %+v", out.Snapshots)
	}
	if len(out.Kills) != 1 || out.Kills[0].Killer != nil || out.Kills[0].Victim == nil || *out.Kills[0].Victim != (reporting.Position{X: 0, Y: 32}) || len(out.Objectives) != 1 || out.Objectives[0].Position != nil {
		t.Fatalf("kills = %+v, objectives = %+v", out.Kills, out.Objectives)
	}
	structures := out.Structures
	if structures.Coverage != (reporting.Coverage{MeasuredGames: 1, CohortGames: 2}) || !slices.Equal(structures.Control, []reporting.StructureControl{
		{Type: "tower", Credit: ratio(1, 2)},
		{Type: "fortifier", Credit: ratio(0, 1)},
		{Type: "base", Credit: ratio(0, 0), Uncredited: 1},
	}) {
		t.Fatalf("structure coverage and rates = %+v, %+v", structures.Coverage, structures.Control)
	}
	if len(structures.Events) != 4 || structures.Events[3] != (reporting.StructureEvent{GameID: "game-a", Type: "base"}) {
		t.Fatal("timeline did not retain the unattributed event with no side or clock")
	}
	out, err = s.Macro(context.Background(), f)
	if err != nil || out.GRID != (reporting.Coverage{CohortGames: 2}) || out.OE.MeasuredGames != 1 || len(out.Kills) != 0 || len(out.Objectives) != 0 {
		t.Fatalf("without GRID: %+v, error %v", out, err)
	}
	if out.Structures.Coverage != out.GRID || out.Structures.Events == nil || len(out.Structures.Events) != 0 || out.Structures.Control[0].Credit.Total != 0 {
		t.Fatalf("without GRID, structure report = %+v", out.Structures)
	}
}

func TestLeagueUsesScopedEvidence(t *testing.T) {
	f := reporting.Filters{Stage: "stage-a", Patch: "15.8"}
	cohort := result{[]any{true, 0, "stage-a", "15.8", "", "", "", false}, [][]any{{"game-a", "blue", "alpha", "beta"}, {"game-a", "red", "beta", "alpha"}}}
	selected := []any{[]string{"game-a", "game-a"}, []string{"blue", "red"}}
	draft := result{selected, [][]any{
		{"game-a", "alpha", "blue", "pick", 1, "ADC", true},
		{"game-a", "beta", "red", "pick", 2, "Bot", false},
		{"game-a", "alpha", "blue", "ban", 4, nil, false},
		{"game-a", "beta", "red", "ban", 4, nil, false},
	}}
	prior := result{[]any{true, 0, "stage-a", "15.7", "", "", "", false}, [][]any{{"game-b", "red", "alpha", "beta"}}}
	s := service(t, cohort, draft, result{selected, [][]any{{"series-a", "alpha", "beta", 1, 1, 0}}}, prior,
		result{[]any{[]string{"game-b"}, []string{"red"}}, [][]any{
			{"game-b", "alpha", "red", "pick", 1, "Bot", false},
			{"game-b", "alpha", "red", "ban", nil, nil, false},
		}},
	)
	out, err := s.League(context.Background(), reporting.LeagueRequest{Filters: f, ComparePatch: "15.7"})
	if err != nil {
		t.Fatal(err)
	}
	if out.Cohort.Games != 1 || !slices.Equal(out.SeriesRecords, []reporting.SeriesRecord{{TeamKey: "alpha", Wins: 1}}) || !slices.Equal(out.Draft.Bans, []reporting.ChampionBan{{ChampionID: 4, Bans: ratio(1, 1)}}) {
		t.Fatalf("league report = %+v", out)
	}
	if !slices.Equal(out.Draft.RolePicks, []reporting.RolePick{
		{Role: reporting.Bot, ChampionID: 1, Picks: ratio(1, 2), Wins: ratio(1, 1)},
		{Role: reporting.Bot, ChampionID: 2, Picks: ratio(1, 2), Wins: ratio(0, 1)},
	}) {
		t.Fatalf("role picks = %+v", out.Draft.RolePicks)
	}
	delta := out.Comparison
	if delta == nil || delta.Previous.ResolvedStage != "stage-a" || len(delta.RolePicks) != 2 || len(delta.Bans) != 1 ||
		*delta.RolePicks[0].Picks.Change != -0.5 || *delta.RolePicks[0].Wins.Change != 1 || delta.RolePicks[1].Wins.Change != nil || *delta.Bans[0].Bans.Change != 1 {
		t.Fatalf("patch comparison = %+v", delta)
	}
}

func TestRostersDistinguishObservedGamesFromMeasuredPlayerEvidence(t *testing.T) {
	f := reporting.Filters{Stage: "stage-a", Patch: "15.8"}
	cohortArgs := []any{true, 0, "stage-a", "15.8", "", "", "", false}
	games := result{cohortArgs, [][]any{
		{"a", "blue", "alpha", "beta"}, {"a", "red", "beta", "alpha"},
		{"b", "red", "alpha", "beta"}, {"c", "blue", "alpha", "beta"},
		{"d", "blue", "alpha", "beta"},
	}}
	selected := []any{[]string{"a", "a", "b", "c", "d"}, []string{"blue", "red", "red", "blue", "blue"}}
	s := service(t, games, result{selected, [][]any{
		{"a", "alpha", "ADC", "Example", 1, true, 2, 1, 3},
		{"b", "alpha", "Mid", "Example", 1, false, 0, 3, 2},
		{"c", "alpha", "Bot", "Example", 9, true, nil, nil, nil},
		{"d", "alpha", "ADC", "Example", 2, true, 4, 0, 1},
		{"a", "beta", "Bot", "Example", 1, false, 0, 0, 0},
		{"b", "alpha", "Top", "Other", 9, false, 7, nil, 3},
	}}, result{args: cohortArgs})
	out, err := s.Rosters(context.Background(), f)
	wantRatio := 3.0
	if err != nil || out.Cohort.Games != 4 || !reflect.DeepEqual(out.Players, []reporting.PlayerRoster{
		{TeamKey: "alpha", Handle: "Example", Games: 4, MeasuredGames: 3,
			KDA:       &reporting.PlayerKDA{Kills: 6, Deaths: 4, Assists: 6, Ratio: &wantRatio},
			Champions: []reporting.PlayedChampion{{ChampionID: 1, Wins: ratio(1, 2)}, {ChampionID: 2, Wins: ratio(1, 1)}}},
		{TeamKey: "alpha", Handle: "Other", Games: 1, Champions: []reporting.PlayedChampion{}},
		{TeamKey: "beta", Handle: "Example", Games: 1, MeasuredGames: 1, KDA: &reporting.PlayerKDA{},
			Champions: []reporting.PlayedChampion{{ChampionID: 1, Wins: ratio(0, 1)}}},
	}) || !slices.Equal(out.Roles, []reporting.RoleRoster{
		{TeamKey: "alpha", Role: reporting.Bot, Handle: "Example", Games: 3},
		{TeamKey: "alpha", Role: reporting.Mid, Handle: "Example", Games: 1},
		{TeamKey: "alpha", Role: reporting.Top, Handle: "Other", Games: 1},
		{TeamKey: "beta", Role: reporting.Bot, Handle: "Example", Games: 1},
	}) {
		t.Fatalf("roster report = %+v, error %v", out, err)
	}
	empty, err := s.Rosters(context.Background(), f)
	if err != nil || empty.Cohort.Games != 0 || !reflect.DeepEqual(empty.Roles, []reporting.RoleRoster{}) ||
		!reflect.DeepEqual(empty.Players, []reporting.PlayerRoster{}) {
		t.Fatalf("empty roster report = %+v, error %v", empty, err)
	}
}

func ratio(n, total int) reporting.Frequency { return reporting.Frequency{N: n, Total: total} }

var championRows = [][]any{{1, "Mike"}, {2, "Oscar"}, {3, "Papa"}, {4, "Tango"}, {5, "lima"}}

// pickFixture gives alpha alphaGames games and beta six more. Alpha picks lima in Mid in every game and Mike in
// Top or Mid, alternating; beta picks Oscar in Mid. Papa is never picked.
func pickFixture(alphaGames int) (games, facts [][]any, ids, sides []string) {
	for i := range alphaGames + 6 {
		id := fmt.Sprintf("synthetic-%d", i)
		ids, sides = append(ids, id), append(sides, "blue")
		if i >= alphaGames {
			games = append(games, []any{id, "blue", "beta", "gamma"})
			facts = append(facts, []any{id, "beta", "blue", "pick", 2, "Mid", false})
			continue
		}
		mikeRole := "Top"
		if i%2 == 1 {
			mikeRole = "Mid"
		}
		games = append(games, []any{id, "blue", "alpha", "gamma"})
		facts = append(facts, []any{id, "alpha", "blue", "pick", 5, "Mid", true},
			[]any{id, "alpha", "blue", "pick", 1, mikeRole, true})
	}
	return games, facts, ids, sides
}

func TestPickRankingUsesTeamThenCohortForRoleAndAllRoles(t *testing.T) {
	for _, tc := range []struct {
		name       string
		alphaGames int
		role       reporting.Role
		eligible   []int
		want       []reporting.Recommendation
	}{
		{"role at five games", 5, reporting.Mid, []int{2, 1, 5, 3, 1}, []reporting.Recommendation{
			{ChampionID: 5, ChampionName: "lima", Primary: ratio(5, 5), Cohort: ratio(5, 13), Why: reporting.TeamRolePicks},
			{ChampionID: 1, ChampionName: "Mike", Primary: ratio(2, 5), Cohort: ratio(2, 13), Why: reporting.TeamRolePicks},
		}},
		{"role below five games", 4, reporting.Mid, []int{2, 1, 5, 3, 1}, []reporting.Recommendation{
			{ChampionID: 2, ChampionName: "Oscar", Primary: ratio(0, 4), Cohort: ratio(6, 12), Why: reporting.CohortRolePicks},
			{ChampionID: 5, ChampionName: "lima", Primary: ratio(4, 4), Cohort: ratio(4, 12), Why: reporting.CohortRolePicks},
			{ChampionID: 1, ChampionName: "Mike", Primary: ratio(2, 4), Cohort: ratio(2, 12), Why: reporting.CohortRolePicks},
		}},
		{"all roles at five games", 5, "", []int{2, 1, 5, 3, 1}, []reporting.Recommendation{
			{ChampionID: 5, ChampionName: "lima", Primary: ratio(5, 5), Cohort: ratio(5, 11), Why: reporting.TeamAllRolePicks},
			{ChampionID: 1, ChampionName: "Mike", Primary: ratio(5, 5), Cohort: ratio(5, 11), Why: reporting.TeamAllRolePicks},
		}},
		{"all roles below five games", 4, "", []int{2, 1, 5, 3, 1}, []reporting.Recommendation{
			{ChampionID: 2, ChampionName: "Oscar", Primary: ratio(0, 4), Cohort: ratio(6, 10), Why: reporting.CohortAllRolePicks},
			{ChampionID: 5, ChampionName: "lima", Primary: ratio(4, 4), Cohort: ratio(4, 10), Why: reporting.CohortAllRolePicks},
			{ChampionID: 1, ChampionName: "Mike", Primary: ratio(4, 4), Cohort: ratio(4, 10), Why: reporting.CohortAllRolePicks},
		}},
		{"locked candidates leave counts unchanged", 5, "", []int{5}, []reporting.Recommendation{
			{ChampionID: 5, ChampionName: "lima", Primary: ratio(5, 5), Cohort: ratio(5, 11), Why: reporting.TeamAllRolePicks},
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			games, facts, ids, sides := pickFixture(tc.alphaGames)
			s := service(t,
				result{[]any{true, 2025, "", "", "", "", "", false}, games},
				result{[]any{ids, sides}, facts},
				result{[]any{tc.eligible}, championRows})
			out, err := s.Recommendations(context.Background(), reporting.RecommendationRequest{
				Filters: reporting.Filters{Season: 2025}, Action: reporting.Pick, Role: tc.role,
				TeamKey: "alpha", EligibleChampionIDs: tc.eligible,
			})
			if err != nil || !reflect.DeepEqual(out.Recommendations, tc.want) {
				t.Fatalf("recommendations = %+v, want %+v; error %v", out.Recommendations, tc.want, err)
			}
		})
	}
}

func TestBanRankingUsesOpponentPicksThenCohortBans(t *testing.T) {
	ids, blue, red := []string{}, []string{}, []string{}
	var games, bans, picks [][]any
	for i := 1; i <= 5; i++ {
		id := fmt.Sprintf("game-%d", i)
		ids, blue, red = append(ids, id), append(blue, "blue"), append(red, "red")
		games = append(games, []any{id, "blue", "alpha", "beta"})
		ban := 2
		if i == 5 {
			ban = 3
		}
		bans = append(bans, []any{id, "alpha", "blue", "ban", ban, nil, false})
		picks = append(picks, []any{id, "beta", "red", "pick", 2, "Jungle", false})
		picks = append(picks, []any{id, "beta", "red", "pick", 3, "Support", false})
		if i <= 4 {
			picks = append(picks, []any{id, "beta", "red", "pick", 1, "Mid", false})
		}
	}
	for _, tc := range []struct {
		name  string
		picks [][]any
		want  []reporting.Recommendation
	}{
		{"opponent picks in five games", picks, []reporting.Recommendation{
			{ChampionID: 2, ChampionName: "Oscar", Primary: ratio(5, 5), Cohort: ratio(4, 5), Why: reporting.OpponentPicks},
			{ChampionID: 3, ChampionName: "Papa", Primary: ratio(5, 5), Cohort: ratio(1, 5), Why: reporting.OpponentPicks},
			{ChampionID: 1, ChampionName: "Mike", Primary: ratio(4, 5), Cohort: ratio(0, 5), Why: reporting.OpponentPicks},
		}},
		{"opponent picks in four games", picks[:len(picks)-2], []reporting.Recommendation{
			{ChampionID: 2, ChampionName: "Oscar", Primary: ratio(4, 4), Cohort: ratio(4, 5), Why: reporting.CohortBans},
			{ChampionID: 3, ChampionName: "Papa", Primary: ratio(4, 4), Cohort: ratio(1, 5), Why: reporting.CohortBans},
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			s := service(t, result{[]any{true, 2025, "", "", "alpha", "beta", "blue", true}, games},
				result{[]any{ids, blue}, bans}, result{[]any{ids, red}, tc.picks}, result{[]any{[]int{1, 3, 2, 4}}, championRows})
			out, err := s.Recommendations(context.Background(), reporting.RecommendationRequest{
				Filters: reporting.Filters{Season: 2025, TeamKey: "alpha", OpponentKey: "beta", Side: reporting.Blue, Last10: true},
				Action:  reporting.Ban, OpponentKey: "beta", EligibleChampionIDs: []int{1, 3, 2, 4},
			})
			if err != nil || !reflect.DeepEqual(out.Recommendations, tc.want) {
				t.Fatalf("ban recommendations = %+v, want %+v; error %v", out.Recommendations, tc.want, err)
			}
		})
	}
}

func TestRecommendationRequestsRejectMismatchedKeysAndRoles(t *testing.T) {
	for _, tc := range []struct {
		name string
		req  reporting.RecommendationRequest
	}{
		{"pick team differs from filter", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025, TeamKey: "alpha"}, Action: reporting.Pick, Role: reporting.Mid, TeamKey: "gamma"}},
		{"pick team is filter opponent", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025, OpponentKey: "beta"}, Action: reporting.Pick, Role: reporting.Mid, TeamKey: "beta"}},
		{"ban opponent differs from filter", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025, TeamKey: "alpha", OpponentKey: "beta"}, Action: reporting.Ban, OpponentKey: "gamma"}},
		{"ban opponent is filter team", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025, TeamKey: "alpha"}, Action: reporting.Ban, OpponentKey: "alpha"}},
		{"ban takes a role", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025}, Action: reporting.Ban, OpponentKey: "beta", Role: reporting.Mid}},
		{"pick role is not a lane", reporting.RecommendationRequest{
			Filters: reporting.Filters{Season: 2025}, Action: reporting.Pick, Role: "adc", TeamKey: "alpha"}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			// Validation fails before any read, so this synthetic database has no results to serve.
			if _, err := service(t).Recommendations(context.Background(), tc.req); !errors.Is(err, reporting.ErrInvalidFilter) {
				t.Fatalf("error = %v, want invalid filter", err)
			}
		})
	}
}
