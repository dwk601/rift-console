package appstore

import (
	"context"
	"errors"

	"riftconsole/internal/draft"
)

type Role string

const (
	Top     Role = "top"
	Jungle  Role = "jungle"
	Mid     Role = "mid"
	Bot     Role = "bot"
	Support Role = "support"
)

func (r Role) Valid() bool {
	switch r {
	case Top, Jungle, Mid, Bot, Support:
		return true
	}
	return false
}

type Tier string

const (
	TierS        Tier = "S"
	TierA        Tier = "A"
	TierB        Tier = "B"
	TierPractice Tier = "Practice"
)

func (t Tier) Valid() bool {
	switch t {
	case TierS, TierA, TierB, TierPractice:
		return true
	}
	return false
}

var ErrTierData = errors.New("appstore: saved champion tiers contain an unsupported label")

type ChampionTier struct {
	Team       draft.TeamKey
	Role       Role
	ChampionID draft.ChampionID
	Tier       Tier
}

func (s *Store) PutTier(ctx context.Context, tier ChampionTier) error {
	if !validTeam(tier.Team) || !tier.Role.Valid() || tier.ChampionID <= 0 || !tier.Tier.Valid() {
		return ErrInvalid
	}
	if _, err := s.db.Exec(ctx, `INSERT INTO app.champion_tiers (team_key, role, champion_id, tier)
		VALUES ($1, $2, $3, $4) ON CONFLICT (team_key, role, champion_id) DO UPDATE SET tier = EXCLUDED.tier`,
		tier.Team, tier.Role, tier.ChampionID, tier.Tier); err != nil {
		return dbError(ctx, "save champion tier", err)
	}
	return nil
}

func (s *Store) ListTiers(ctx context.Context, team draft.TeamKey, role Role) ([]ChampionTier, error) {
	if !validTeam(team) || !role.Valid() {
		return nil, ErrInvalid
	}
	rows, err := s.db.Query(ctx, `SELECT team_key, role, champion_id, tier
		FROM app.champion_tiers WHERE team_key = $1 AND role = $2 ORDER BY champion_id`, team, role)
	tiers, err := collect[ChampionTier](ctx, "list champion tiers", rows, err)
	if err != nil {
		return nil, err
	}
	for _, tier := range tiers {
		if !tier.Tier.Valid() {
			return nil, ErrTierData
		}
	}
	return tiers, nil
}
