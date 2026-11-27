//go:build unix

package main

import (
	"context"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"riftconsole/bootstrap"
	"riftconsole/internal/appstore"
	"riftconsole/internal/dbconn"
)

const containerName = "c9-etl-db"

var scram = regexp.MustCompile(`^SCRAM-SHA-256\$4096:[a-zA-Z0-9+/]{22}==\$[a-zA-Z0-9+/]{43}=:[a-zA-Z0-9+/]{43}=$`)

func provisionSQL(verifier string) (string, error) {
	if !scram.MatchString(verifier) {
		return "", errors.New("invalid runtime verifier")
	}
	migrations, err := appstore.MigrationSQL()
	if err != nil {
		return "", err
	}
	return `BEGIN;
SET LOCAL search_path TO pg_catalog, pg_temp;
SET LOCAL log_statement TO 'none';
SET LOCAL log_min_error_statement TO 'panic';
SET LOCAL log_min_duration_statement TO -1;
SELECT pg_advisory_xact_lock(hashtext('c9data.etl.prepare_reload'), 1);
` + bootstrap.AppAccess + `
CREATE TABLE IF NOT EXISTS c9_target.app_runtime (
    role_oid oid PRIMARY KEY
);
DO $role$
DECLARE
    existing pg_authid%ROWTYPE;
    marker oid := to_regclass('c9_target.app_runtime');
BEGIN
    IF NOT EXISTS (
        SELECT FROM pg_class c WHERE c.oid = marker AND c.relkind = 'r' AND c.relowner = 'postgres'::regrole
          AND NOT EXISTS (SELECT FROM aclexplode(c.relacl) a WHERE a.grantee <> c.relowner)
          AND NOT EXISTS (SELECT FROM pg_attribute a WHERE a.attrelid = c.oid AND a.attacl IS NOT NULL)
    ) THEN
        RAISE EXCEPTION 'runtime identity requires a protected provisioning marker';
    END IF;
    SELECT * INTO existing FROM pg_authid WHERE rolname = 'c9_runtime';
    IF NOT FOUND THEN
        IF EXISTS (SELECT FROM c9_target.app_runtime) THEN
            RAISE EXCEPTION 'the previously provisioned login is missing';
        END IF;
        CREATE ROLE c9_runtime LOGIN NOINHERIT PASSWORD '` + verifier + `';
        INSERT INTO c9_target.app_runtime SELECT oid FROM pg_roles WHERE rolname = 'c9_runtime';
    ELSIF NOT existing.rolcanlogin OR existing.rolinherit
       OR existing.rolsuper OR existing.rolcreatedb OR existing.rolcreaterole
       OR existing.rolreplication OR existing.rolbypassrls
       OR existing.rolpassword IS DISTINCT FROM '` + verifier + `'
       OR ARRAY(SELECT role_oid FROM c9_target.app_runtime) <> ARRAY[existing.oid]
       OR EXISTS (SELECT FROM pg_auth_members WHERE member = existing.oid OR roleid = existing.oid) THEN
        RAISE EXCEPTION 'runtime login differs from the provisioned identity';
    END IF;
    EXECUTE format('GRANT CONNECT ON DATABASE %I TO c9_runtime', current_database());
END
$role$;
SET LOCAL ROLE c9_app;
` + migrations + `
RESET ROLE;
` + bootstrap.AppRuntimeGrants + `
COMMIT;
`, nil
}

func docker(ctx context.Context, input string, args ...string) (string, error) {
	cmd := exec.CommandContext(ctx, "docker", args...)
	if args[0] == "--host" {
		for _, setting := range os.Environ() {
			if !strings.HasPrefix(setting, "DOCKER_CONTEXT=") && !strings.HasPrefix(setting, "DOCKER_HOST=") {
				cmd.Env = append(cmd.Env, setting)
			}
		}
	}
	cmd.Stdin = strings.NewReader(input)
	out, err := cmd.Output()
	if err != nil {
		return "", errors.New("local Docker command failed")
	}
	return strings.TrimSpace(string(out)), nil
}

func localTarget(ctx context.Context) (string, string, error) {
	if os.Getenv("DOCKER_HOST") != "" {
		return "", "", errors.New("unset DOCKER_HOST and select the local Unix Docker context")
	}
	endpoint, err := docker(ctx, "", "context", "inspect", "--format", "{{.Endpoints.docker.Host}}")
	path, unix := strings.CutPrefix(endpoint, "unix://")
	if err != nil || !unix || !filepath.IsAbs(path) || strings.ContainsAny(path, "\r\n\t ") {
		return "", "", errors.New("a local Unix Docker context is required")
	}
	info, err := os.Stat(path)
	if err != nil || info.Mode()&os.ModeSocket == 0 {
		return "", "", errors.New("the local Docker socket is not available")
	}
	const format = `{{.Id}} {{index .Config.Labels "com.docker.compose.project"}} {{index .Config.Labels "com.docker.compose.service"}} {{.Config.Image}} {{.State.Running}} {{range index .NetworkSettings.Ports "55432/tcp"}}{{.HostIp}}:{{.HostPort}} {{end}}`
	out, err := docker(ctx, "", "--host", endpoint, "inspect", "--type", "container", "--format", format, containerName)
	fields := strings.Fields(out)
	if err != nil || len(fields) != 6 || fields[1] != "c9-etl" || fields[2] != "postgres" || fields[3] != "postgres:16-alpine" ||
		fields[4] != "true" || fields[5] != "127.0.0.1:55432" {
		return "", "", errors.New("the dedicated c9-etl Compose container must already be running")
	}
	return endpoint, fields[0], nil
}

func apply(ctx context.Context) error {
	if _, set := os.LookupEnv("PGSERVICE"); set {
		return errors.New("unset PGSERVICE before provisioning local runtime access")
	}
	endpoint, container, err := localTarget(ctx)
	if err != nil {
		return err
	}
	verifier, err := dbconn.EnsureRuntimeCredential()
	if err != nil {
		return err
	}
	sql, err := provisionSQL(verifier)
	if err != nil {
		return err
	}
	args := []string{"--host", endpoint, "exec", "-i", "--user", "postgres", container,
		"psql", "-XqAt", "--no-password", "--set=ON_ERROR_STOP=1", "--username=postgres",
		"--host=/var/run/postgresql", "--port=55432", "--dbname=c9"}
	if _, err := docker(ctx, sql, args...); err != nil {
		return errors.New("app provisioning failed; check the dedicated storage bootstrap, mounted HBA, app migration history and runtime credential")
	}
	if result, err := docker(ctx, "SELECT pg_catalog.pg_reload_conf();", args...); err != nil || result != "t" {
		return errors.New("app changes committed, but PostgreSQL could not reload its runtime HBA")
	}
	for range 5 {
		pool, err := dbconn.OpenRuntime(ctx)
		if err == nil {
			pool.Close()
			return nil
		}
		select {
		case <-ctx.Done():
			return errors.New("app changes committed, but runtime login verification timed out")
		case <-time.After(200 * time.Millisecond):
		}
	}
	return errors.New("app changes committed, but runtime login verification failed")
}

func main() {
	if len(os.Args) != 1 {
		fmt.Fprintln(os.Stderr, "usage: go run ./cmd/c9-app-provision")
		os.Exit(2)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 45*time.Second)
	defer cancel()
	if err := apply(ctx); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
	fmt.Println("App provisioning OK: migration owner and restricted runtime verified.")
}
