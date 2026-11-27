package appstore

import (
	"context"

	"github.com/jackc/pgx/v5"

	"riftconsole/internal/draft"
)

type SeriesID int64

type SeriesSummary struct {
	ID       SeriesID
	Format   draft.Format
	TeamA    draft.TeamKey
	TeamB    draft.TeamKey
	Revision draft.Revision
}

type SavedSeries struct {
	ID    SeriesID
	State draft.Series
}

func (s *Store) CreateSeries(ctx context.Context, format draft.Format, teamA, teamB draft.TeamKey) (SavedSeries, error) {
	if !validTeam(teamA) || !validTeam(teamB) {
		return SavedSeries{}, draft.ErrInvalidTeam
	}
	state, err := draft.NewSeries(format, teamA, teamB)
	if err != nil {
		return SavedSeries{}, err
	}
	out := SavedSeries{State: state}
	err = s.db.QueryRow(ctx, `INSERT INTO app.series (format, team_a, team_b)
		VALUES ($1, $2, $3) RETURNING id`, format, teamA, teamB).Scan(&out.ID)
	if err != nil {
		return SavedSeries{}, dbError(ctx, "create series", err)
	}
	return out, nil
}

func (s *Store) ListSeries(ctx context.Context) ([]SeriesSummary, error) {
	rows, err := s.db.Query(ctx, `SELECT id, format, team_a, team_b, revision FROM app.series ORDER BY id DESC`)
	return collect[SeriesSummary](ctx, "list series", rows, err)
}

func (s *Store) GetSeries(ctx context.Context, id SeriesID) (SavedSeries, error) {
	return readSeries(ctx, s, id, func(state draft.Series, _ []HistoryEntry) SavedSeries {
		return SavedSeries{ID: id, State: state}
	})
}

func (s *Store) History(ctx context.Context, id SeriesID) ([]HistoryEntry, error) {
	return readSeries(ctx, s, id, func(_ draft.Series, history []HistoryEntry) []HistoryEntry { return history })
}

func readSeries[T any](ctx context.Context, s *Store, id SeriesID, result func(draft.Series, []HistoryEntry) T) (T, error) {
	return transact(ctx, s.db, pgx.TxOptions{IsoLevel: pgx.RepeatableRead, AccessMode: pgx.ReadOnly}, func(tx pgx.Tx) (T, error) {
		var zero T
		header, err := loadSummary(ctx, tx, id, false)
		if err != nil {
			return zero, err
		}
		state, history, err := replay(ctx, tx, header)
		if err != nil {
			return zero, err
		}
		return result(state, history), nil
	})
}

func (s *Store) ApplyCommand(ctx context.Context, id SeriesID, expected draft.Revision, command Command) (SavedSeries, error) {
	return transact(ctx, s.db, pgx.TxOptions{IsoLevel: pgx.ReadCommitted}, func(tx pgx.Tx) (SavedSeries, error) {
		header, err := loadSummary(ctx, tx, id, true)
		if err != nil {
			return SavedSeries{}, err
		}
		if expected != header.Revision {
			return SavedSeries{}, draft.ErrStaleRevision
		}
		state, _, err := replay(ctx, tx, header)
		if err != nil {
			return SavedSeries{}, err
		}
		next, err := command.Apply(state, expected)
		if err != nil {
			return SavedSeries{}, err
		}
		if _, err = tx.Exec(ctx, `INSERT INTO app.series_commands
			(series_id, revision, kind, team_key, side, action, champion_id) VALUES ($1, $2, $3, $4, $5, $6, $7)`,
			id, next.Revision(), command.Kind, command.Team, command.Action.Side, command.Action.Kind, command.Action.ChampionID); err != nil {
			return SavedSeries{}, dbError(ctx, "append draft command", err)
		}
		if _, err = tx.Exec(ctx, `UPDATE app.series SET revision = $2 WHERE id = $1`, id, next.Revision()); err != nil {
			return SavedSeries{}, dbError(ctx, "advance series revision", err)
		}
		return SavedSeries{ID: id, State: next}, nil
	})
}

func loadSummary(ctx context.Context, tx pgx.Tx, id SeriesID, lock bool) (SeriesSummary, error) {
	query := `SELECT id, format, team_a, team_b, revision FROM app.series WHERE id = $1`
	if lock {
		query += ` FOR UPDATE`
	}
	var out SeriesSummary
	err := tx.QueryRow(ctx, query, id).Scan(&out.ID, &out.Format, &out.TeamA, &out.TeamB, &out.Revision)
	if err != nil {
		return SeriesSummary{}, dbError(ctx, "read series", err)
	}
	return out, nil
}

func replay(ctx context.Context, tx pgx.Tx, header SeriesSummary) (draft.Series, []HistoryEntry, error) {
	state, err := draft.NewSeries(header.Format, header.TeamA, header.TeamB)
	if err != nil || !validTeam(header.TeamA) || !validTeam(header.TeamB) {
		return draft.Series{}, nil, ErrHistory
	}
	rows, err := tx.Query(ctx, `SELECT revision, kind, team_key, side, action, champion_id
		FROM app.series_commands WHERE series_id = $1 ORDER BY revision`, header.ID)
	if err != nil {
		return draft.Series{}, nil, dbError(ctx, "read draft history", err)
	}
	defer rows.Close()
	history := make([]HistoryEntry, 0)
	for rows.Next() {
		var entry HistoryEntry
		c := &entry.Command
		if err := rows.Scan(&entry.Revision, &c.Kind, &c.Team, &c.Action.Side, &c.Action.Kind, &c.Action.ChampionID); err != nil {
			return draft.Series{}, nil, dbError(ctx, "read draft command", err)
		}
		next, err := c.Apply(state, state.Revision())
		if err != nil || next.Revision() != entry.Revision {
			return draft.Series{}, nil, ErrHistory
		}
		state = next
		history = append(history, entry)
	}
	if err := rows.Err(); err != nil {
		return draft.Series{}, nil, dbError(ctx, "read draft history", err)
	}
	if header.Revision != state.Revision() {
		return draft.Series{}, nil, ErrHistory
	}
	return state, history, nil
}
