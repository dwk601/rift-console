package appstore

import (
	"crypto/sha256"
	"embed"
	"errors"
	"fmt"
	"strconv"
	"strings"
)

//go:embed migrations/*.sql
var migrations embed.FS

var ErrMigrationHistory = errors.New("appstore: migration history does not match embedded migrations")

// MigrationSQL is the owner-only batch that cmd/c9-app-provision runs through psql.
// Only the integration tests behind the appstore_integration tag apply it through pgx.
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
