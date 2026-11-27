package appstore

import (
	"context"
	"errors"
	"math"
	"strings"
	"unicode/utf8"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"

	"riftconsole/internal/draft"
)

var (
	ErrPlanRevisionsUnavailable = errors.New("appstore: game plan revisions unavailable")
	ErrStalePlanRevision        = errors.New("appstore: stale game plan revision")
)

type PlanGame struct {
	SeriesID   SeriesID
	PlanID     PlanID
	GameNumber int
}

type GamePlan struct {
	Side            draft.Side         `json:"side"`
	PriorityBans    []draft.ChampionID `json:"priorityBans"`
	FirstPickTarget *draft.ChampionID  `json:"firstPickTarget,omitempty"`
	FlexPicks       []draft.ChampionID `json:"flexPicks"`
	WinCondition    string             `json:"winCondition"`
	Status          string             `json:"status"`
}

type GamePlanRevision struct {
	Revision int64 `json:"revision"`
	GamePlan
}

func (p GamePlan) Validate() error {
	if (p.Side != draft.Blue && p.Side != draft.Red) || (p.Status != "draft" && p.Status != "ready") ||
		!validPlanChampions(p.PriorityBans) || !validPlanChampions(p.FlexPicks) ||
		(p.FirstPickTarget != nil && *p.FirstPickTarget <= 0) || !utf8.ValidString(p.WinCondition) ||
		strings.ContainsRune(p.WinCondition, 0) || utf8.RuneCountInString(p.WinCondition) > 500 {
		return ErrInvalid
	}
	return nil
}

func validPlanChampions(ids []draft.ChampionID) bool {
	if ids == nil || len(ids) > 5 {
		return false
	}
	for i, id := range ids {
		if id <= 0 {
			return false
		}
		for _, prior := range ids[:i] {
			if prior == id {
				return false
			}
		}
	}
	return true
}

const planRevisionsExist = `to_regclass('app.coach_plan_game_revisions') IS NOT NULL`

func (s *Store) PlanRevisionsAvailable(ctx context.Context) (bool, error) {
	var available bool
	if err := s.db.QueryRow(ctx, `SELECT `+planRevisionsExist).Scan(&available); err != nil {
		return false, dbError(ctx, "check game plan revision availability", err)
	}
	return available, nil
}

func (s *Store) CreateGamePlan(ctx context.Context, seriesID SeriesID, gameNumber int, details GamePlan) (CoachPlan, error) {
	if gameNumber < 1 || gameNumber > 5 {
		return CoachPlan{}, ErrInvalid
	}
	if err := details.Validate(); err != nil {
		return CoachPlan{}, err
	}
	return transact(ctx, s.db, pgx.TxOptions{}, func(tx pgx.Tx) (CoachPlan, error) {
		var format int
		var available bool
		if err := tx.QueryRow(ctx, `SELECT format, `+planRevisionsExist+` FROM app.series WHERE id = $1`, seriesID).
			Scan(&format, &available); err != nil {
			return CoachPlan{}, dbError(ctx, "read new game plan scope", err)
		}
		if gameNumber > format {
			return CoachPlan{}, ErrInvalid
		}
		if !available {
			return CoachPlan{}, ErrPlanRevisionsUnavailable
		}
		plan, err := insertPlan(ctx, tx, seriesID)
		if err != nil {
			return CoachPlan{}, err
		}
		_, err = appendPlanRevision(ctx, tx, PlanGame{seriesID, plan.ID, gameNumber}, 0, details)
		return plan, err
	})
}

func (s *Store) checkPlanGame(ctx context.Context, game PlanGame) error {
	if game.SeriesID <= 0 || game.PlanID <= 0 || game.GameNumber < 1 || game.GameNumber > 5 {
		return ErrInvalid
	}
	var format int
	if err := s.db.QueryRow(ctx, `SELECT s.format FROM app.coach_plans p JOIN app.series s ON s.id = p.series_id
		WHERE p.id = $1 AND s.id = $2`, game.PlanID, game.SeriesID).Scan(&format); err != nil {
		return dbError(ctx, "read game plan scope", err)
	}
	if game.GameNumber > format {
		return ErrInvalid
	}
	return nil
}

func (s *Store) ListPlanRevisions(ctx context.Context, game PlanGame) ([]GamePlanRevision, error) {
	if err := s.checkPlanGame(ctx, game); err != nil {
		return nil, err
	}
	rows, err := s.db.Query(ctx, `SELECT revision, side, priority_bans, first_pick_target, flex_picks, win_condition, status
		FROM app.coach_plan_game_revisions WHERE plan_id = $1 AND game_number = $2 ORDER BY revision DESC`,
		game.PlanID, game.GameNumber)
	if err != nil {
		return nil, planRevisionError(ctx, "read game plan history", err)
	}
	defer rows.Close()
	result := make([]GamePlanRevision, 0)
	for rows.Next() {
		var r GamePlanRevision
		if err := rows.Scan(&r.Revision, &r.Side, &r.PriorityBans, &r.FirstPickTarget, &r.FlexPicks, &r.WinCondition, &r.Status); err != nil {
			return nil, dbError(ctx, "read game plan revision", err)
		}
		result = append(result, r)
	}
	if err := rows.Err(); err != nil {
		return nil, planRevisionError(ctx, "read game plan history", err)
	}
	return result, nil
}

func (s *Store) AppendPlanRevision(ctx context.Context, game PlanGame, expected int64, details GamePlan) (GamePlanRevision, error) {
	if expected < 0 || expected == math.MaxInt64 {
		return GamePlanRevision{}, ErrInvalid
	}
	if err := details.Validate(); err != nil {
		return GamePlanRevision{}, err
	}
	if err := s.checkPlanGame(ctx, game); err != nil {
		return GamePlanRevision{}, err
	}
	return appendPlanRevision(ctx, s.db, game, expected, details)
}

type planGameWriter interface {
	Exec(context.Context, string, ...any) (pgconn.CommandTag, error)
}

func appendPlanRevision(ctx context.Context, db planGameWriter, game PlanGame, expected int64, details GamePlan) (GamePlanRevision, error) {
	// The PK also rejects writers whose snapshots both saw the same latest revision.
	tag, err := db.Exec(ctx, `INSERT INTO app.coach_plan_game_revisions
		(plan_id, game_number, revision, side, priority_bans, first_pick_target, flex_picks, win_condition, status)
		SELECT $1, $2, $3, $4, $5, $6, $7, $8, $9
		WHERE (SELECT COALESCE(max(revision), 0) FROM app.coach_plan_game_revisions
		       WHERE plan_id = $1 AND game_number = $2) = $3::bigint - 1
		ON CONFLICT (plan_id, game_number, revision) DO NOTHING`,
		game.PlanID, game.GameNumber, expected+1, details.Side, details.PriorityBans, details.FirstPickTarget,
		details.FlexPicks, details.WinCondition, details.Status)
	if err != nil {
		return GamePlanRevision{}, planRevisionError(ctx, "append game plan revision", err)
	}
	if tag.RowsAffected() == 0 {
		return GamePlanRevision{}, ErrStalePlanRevision
	}
	return GamePlanRevision{expected + 1, details}, nil
}

func planRevisionError(ctx context.Context, operation string, err error) error {
	var pgErr *pgconn.PgError
	if errors.As(err, &pgErr) && pgErr.Code == "42P01" {
		return ErrPlanRevisionsUnavailable
	}
	return dbError(ctx, operation, err)
}
