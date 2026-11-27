ALTER TABLE app.champion_tiers
    ADD CONSTRAINT champion_tiers_tier_exact_check CHECK (tier COLLATE "C" IN ('S', 'A', 'B', 'Practice'));

ALTER TABLE app.champion_tiers DROP CONSTRAINT champion_tiers_tier_check;
