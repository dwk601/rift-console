package appstore

import (
	"context"
	"crypto/sha256"
	"embed"
	"errors"
	"fmt"
	"strconv"
	"strings"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
)

//go:embed migrations/*.sql
var migrations embed.FS

var ErrMigrationHistory = errors.New("appstore: migration history does not match embedded migrations")

// MigrationSQL is the owner-only batch used by pgx and by the local provisioner.
// It requires an enclosing transaction and does not grant any privileges.
func MigrationSQL() (string, error) {
	files, err := migrations.ReadDir("migrations")
	if err != nil || len(files) == 0 {
		return "", ErrMigrationHistory
	}
	var ledger, pending strings.Builder
	for i, file := range files {
		prefix, _, _ := strings.Cut(file.Name(), "_")
		version, err := strconv.Atoi(prefix)
		if err != nil || version != i+1 {
			return "", ErrMigrationHistory
		}
		sql, err := migrations.ReadFile("migrations/" + file.Name())
		if err != nil || strings.Contains(string(sql), "$app_apply$") || strings.Contains(string(sql), "$app_file$") {
			return "", ErrMigrationHistory
		}
		digest := sha256.Sum256(sql)
		if i != 0 {
			ledger.WriteString(", ")
		}
		fmt.Fprintf(&ledger, "(%d, decode('%x', 'hex'))", version, digest)
		fmt.Fprintf(&pending, `
		IF installed < %d THEN
			EXECUTE $app_file$%s$app_file$;
			INSERT INTO app.schema_migrations (version, digest) VALUES (%d, decode('%x', 'hex'));
		END IF;`, version, sql, version, digest)
	}
	return fmt.Sprintf(`
SET LOCAL search_path TO pg_catalog, pg_temp;
SELECT pg_advisory_xact_lock(hashtext('riftconsole.appstore.migrate'), 1);
CREATE TABLE IF NOT EXISTS app.schema_migrations (
	version integer PRIMARY KEY CHECK (version > 0),
	digest bytea NOT NULL CHECK (octet_length(digest) = 32)
);
DO $app_apply$
DECLARE installed integer := (SELECT count(*) FROM app.schema_migrations);
BEGIN
	IF EXISTS (
		SELECT version, digest FROM app.schema_migrations
		EXCEPT SELECT version, digest FROM (VALUES %s) AS expected(version, digest) WHERE version <= installed
	) THEN
		RAISE EXCEPTION USING ERRCODE = 'P9001', MESSAGE = 'app migration history mismatch';
	END IF;
	%s
END
$app_apply$;
`, ledger.String(), pending.String()), nil
}

// Migrate applies only new migrations in the pre-provisioned app schema as its owner.
func (s *Store) Migrate(ctx context.Context) error {
	sql, err := MigrationSQL()
	if err != nil {
		return err
	}
	_, err = transact(ctx, s.db, pgx.TxOptions{IsoLevel: pgx.ReadCommitted}, func(tx pgx.Tx) (struct{}, error) {
		_, err := tx.Exec(ctx, sql)
		if err == nil {
			return struct{}{}, nil
		}
		var pgErr *pgconn.PgError
		if errors.As(err, &pgErr) && pgErr.Code == "P9001" {
			return struct{}{}, ErrMigrationHistory
		}
		if errors.As(err, &pgErr) && pgErr.Code == "23514" && pgErr.ConstraintName == "champion_tiers_tier_exact_check" {
			return struct{}{}, ErrTierData
		}
		return struct{}{}, dbError(ctx, "apply migrations", err)
	})
	return err
}
