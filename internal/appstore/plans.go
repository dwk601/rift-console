package appstore

import (
	"context"

	"github.com/jackc/pgx/v5"

	"riftconsole/internal/draft"
)

type PlanID int64

type CoachPlan struct {
	ID       PlanID
	SeriesID SeriesID
	Choices  []draft.Action
}

func (s *Store) CreatePlan(ctx context.Context, seriesID SeriesID, choices []draft.Action) (CoachPlan, error) {
	if len(choices) == 0 || len(choices) > 20 {
		return CoachPlan{}, ErrInvalid
	}
	for _, choice := range choices {
		if (choice.Side != draft.Blue && choice.Side != draft.Red) ||
			(choice.Kind != draft.Pick && choice.Kind != draft.Ban) || choice.ChampionID <= 0 {
			return CoachPlan{}, ErrInvalid
		}
	}
	return transact(ctx, s.db, pgx.TxOptions{}, func(tx pgx.Tx) (CoachPlan, error) {
		plan, err := insertPlan(ctx, tx, seriesID)
		if err != nil {
			return CoachPlan{}, err
		}
		plan.Choices = append(plan.Choices, choices...)
		for i, choice := range plan.Choices {
			if _, err := tx.Exec(ctx, `INSERT INTO app.coach_plan_choices (plan_id, position, side, action, champion_id)
				VALUES ($1, $2, $3, $4, $5)`, plan.ID, i+1, choice.Side, choice.Kind, choice.ChampionID); err != nil {
				return CoachPlan{}, dbError(ctx, "save coach plan choice", err)
			}
		}
		return plan, nil
	})
}

func insertPlan(ctx context.Context, tx pgx.Tx, seriesID SeriesID) (CoachPlan, error) {
	plan := CoachPlan{SeriesID: seriesID, Choices: make([]draft.Action, 0)}
	err := tx.QueryRow(ctx, `INSERT INTO app.coach_plans (series_id)
		SELECT id FROM app.series WHERE id = $1 RETURNING id`, seriesID).Scan(&plan.ID)
	if err != nil {
		return CoachPlan{}, dbError(ctx, "create coach plan", err)
	}
	return plan, nil
}

const selectPlans = `SELECT p.id, p.series_id, c.side, c.action, c.champion_id
	FROM app.coach_plans p LEFT JOIN app.coach_plan_choices c ON c.plan_id = p.id `

func (s *Store) ListPlans(ctx context.Context, seriesID SeriesID) ([]CoachPlan, error) {
	return s.readPlans(ctx, selectPlans+`WHERE p.series_id = $1 ORDER BY p.id DESC, c.position`, seriesID)
}

func (s *Store) GetPlan(ctx context.Context, id PlanID) (CoachPlan, error) {
	plans, err := s.readPlans(ctx, selectPlans+`WHERE p.id = $1 ORDER BY c.position`, id)
	if err != nil {
		return CoachPlan{}, err
	}
	if len(plans) == 0 {
		return CoachPlan{}, ErrNotFound
	}
	return plans[0], nil
}

func (s *Store) readPlans(ctx context.Context, query string, key any) ([]CoachPlan, error) {
	rows, err := s.db.Query(ctx, query, key)
	if err != nil {
		return nil, dbError(ctx, "read coach plans", err)
	}
	defer rows.Close()
	plans := make([]CoachPlan, 0)
	for rows.Next() {
		var plan CoachPlan
		var side *draft.Side
		var kind *draft.Kind
		var champion *draft.ChampionID
		if err := rows.Scan(&plan.ID, &plan.SeriesID, &side, &kind, &champion); err != nil {
			return nil, dbError(ctx, "read coach plan choice", err)
		}
		if len(plans) == 0 || plans[len(plans)-1].ID != plan.ID {
			plan.Choices = make([]draft.Action, 0)
			plans = append(plans, plan)
		}
		if side != nil {
			last := &plans[len(plans)-1]
			last.Choices = append(last.Choices, draft.Action{Side: *side, Kind: *kind, ChampionID: *champion})
		}
	}
	if err := rows.Err(); err != nil {
		return nil, dbError(ctx, "read coach plans", err)
	}
	return plans, nil
}
