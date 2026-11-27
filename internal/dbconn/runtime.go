//go:build unix

package dbconn

import (
	"context"
	"crypto/hmac"
	"crypto/pbkdf2"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"syscall"

	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgxpool"
)

const runtimeFile = "c9-runtime.dsn"

var runtimeDSN = regexp.MustCompile(`^postgresql://c9_runtime:([0-9a-f]{64})@127\.0\.0\.1:55432/c9\n$`)

func private(info os.FileInfo, mode os.FileMode) bool {
	stat, ok := info.Sys().(*syscall.Stat_t)
	return ok && stat.Uid == uint32(os.Geteuid()) && info.Mode() == mode
}

func runtimeDirectory(create bool) (*os.Root, error) {
	home, err := os.UserHomeDir()
	if err != nil || !filepath.IsAbs(home) {
		return nil, ErrInvalidDSN
	}
	path := filepath.Join(home, ".c9-local")
	if create {
		if err := os.Mkdir(path, 0700); err != nil && !errors.Is(err, os.ErrExist) {
			return nil, ErrInvalidDSN
		}
	}
	info, err := os.Lstat(path)
	if errors.Is(err, os.ErrNotExist) {
		return nil, ErrMissingDSN
	}
	if err != nil || !private(info, os.ModeDir|0700) {
		return nil, ErrInvalidDSN
	}
	root, err := os.OpenRoot(path)
	if err != nil {
		return nil, ErrInvalidDSN
	}
	actual, err := root.Stat(".")
	if err != nil || !os.SameFile(info, actual) || !private(actual, os.ModeDir|0700) {
		root.Close()
		return nil, ErrInvalidDSN
	}
	return root, nil
}

func runtimePassword(root *os.Root) (string, error) {
	info, err := root.Lstat(runtimeFile)
	if errors.Is(err, os.ErrNotExist) {
		return "", ErrMissingDSN
	}
	if err != nil || !private(info, 0600) {
		return "", ErrInvalidDSN
	}
	file, err := root.OpenFile(runtimeFile, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", ErrInvalidDSN
	}
	defer file.Close()
	actual, err := file.Stat()
	if err != nil || !os.SameFile(info, actual) || !private(actual, 0600) {
		return "", ErrInvalidDSN
	}
	value, err := io.ReadAll(io.LimitReader(file, 256))
	if err != nil {
		return "", ErrInvalidDSN
	}
	match := runtimeDSN.FindSubmatch(value)
	if match == nil {
		return "", ErrInvalidDSN
	}
	return string(match[1]), nil
}

// EnsureRuntimeCredential creates the private local file if absent and returns only
// its SCRAM verifier for the provisioning transaction. It never rotates a credential.
func EnsureRuntimeCredential() (string, error) {
	root, err := runtimeDirectory(true)
	if err != nil {
		return "", err
	}
	defer root.Close()
	password, err := runtimePassword(root)
	if errors.Is(err, ErrMissingDSN) {
		secret := make([]byte, 32)
		rand.Read(secret)
		password = hex.EncodeToString(secret)
		file, err := root.OpenFile(runtimeFile, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0600)
		if err != nil {
			return "", ErrInvalidDSN
		}
		_, writeErr := fmt.Fprintf(file, "postgresql://c9_runtime:%s@127.0.0.1:55432/c9\n", password)
		syncErr := file.Sync()
		if err := file.Close(); err != nil || writeErr != nil || syncErr != nil {
			return "", ErrInvalidDSN
		}
	} else if err != nil {
		return "", err
	}
	return runtimeVerifier(password)
}

func runtimeVerifier(password string) (string, error) {
	// The password has 256 random bits. Deriving the salt from it makes repeat
	// provisioning verifiable without storing or rotating a second secret.
	salt := sha256.Sum256([]byte("c9-runtime SCRAM salt:" + password))
	const iterations = 4096
	key, err := pbkdf2.Key(sha256.New, password, salt[:16], iterations, sha256.Size)
	if err != nil {
		return "", ErrInvalidDSN
	}
	mac := func(label string) []byte {
		h := hmac.New(sha256.New, key)
		h.Write([]byte(label))
		return h.Sum(nil)
	}
	stored := sha256.Sum256(mac("Client Key"))
	b64 := base64.StdEncoding.EncodeToString
	return fmt.Sprintf("SCRAM-SHA-256$%d:%s$%s:%s", iterations, b64(salt[:16]), b64(stored[:]), b64(mac("Server Key"))), nil
}

// OpenRuntime opens the provisioned local runtime pool without taking or returning a DSN.
func OpenRuntime(ctx context.Context) (*pgxpool.Pool, error) {
	return openRuntime(ctx, "127.0.0.1", "c9")
}

func openRuntime(ctx context.Context, host, database string) (*pgxpool.Pool, error) {
	if _, set := os.LookupEnv("PGSERVICE"); set {
		return nil, ErrInvalidDSN
	}
	root, err := runtimeDirectory(false)
	if err != nil {
		return nil, err
	}
	defer root.Close()
	password, err := runtimePassword(root)
	if err != nil {
		return nil, err
	}
	config, err := pgxpool.ParseConfig("host=" + host + " port=55432 dbname=" + database + " user=c9_runtime password=" + password +
		" sslmode=disable sslnegotiation=postgres channel_binding=disable require_auth=scram-sha-256 target_session_attrs=any")
	if err != nil {
		return nil, ErrInvalidDSN
	}
	config.ConnConfig.RuntimeParams = map[string]string{"search_path": "pg_catalog,pg_temp"}
	config.AfterConnect = func(ctx context.Context, conn *pgx.Conn) error {
		var ok bool
		err := conn.QueryRow(ctx, `SELECT current_database() = $1 AND session_user = 'c9_runtime'
			AND current_user = session_user AND rolcanlogin
			AND NOT (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls)
			AND NOT EXISTS (SELECT FROM pg_auth_members WHERE member = r.oid)
			AND NOT has_database_privilege(current_database(), 'CREATE,TEMPORARY')
			AND has_schema_privilege('app', 'USAGE') AND NOT has_schema_privilege('app', 'CREATE')
			AND NOT has_schema_privilege('grid', 'USAGE,CREATE')
			AND NOT has_schema_privilege('c9_etl', 'USAGE,CREATE')
			FROM pg_roles r WHERE rolname = current_user`, database).Scan(&ok)
		if err != nil || !ok {
			return ErrConnect
		}
		return nil
	}
	return openPool(ctx, config)
}
