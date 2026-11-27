package dbconn

import (
	"context"
	"errors"
	"fmt"
	"net"
	"testing"
	"time"

	"github.com/jackc/pgx/v5/pgproto3"
)

func TestHostedPoolChecksSessionIdentity(t *testing.T) {
	t.Setenv("HOME", "")
	t.Setenv("PGSERVICE", "")
	t.Setenv("PGOPTIONS", "")
	t.Setenv("PGREQUIREAUTH", "")
	t.Setenv("PGTARGETSESSIONATTRS", "")
	for _, tc := range []struct {
		name, current, session string
		want                   error
	}{
		{name: "runtime", current: "c9_runtime", session: "c9_runtime"},
		{name: "different current user", current: "other_role", session: "c9_runtime", want: ErrConnect},
		{name: "different session user", current: "c9_runtime", session: "other_role", want: ErrConnect},
		{name: "server error", want: ErrConnect},
	} {
		t.Run(tc.name, func(t *testing.T) {
			dsn := fmt.Sprintf("postgresql://c9_runtime:%s@192.0.2.1/game?sslmode=disable", "synthetic-fixture")
			config, err := hostedRuntimeConfig(dsn)
			if err != nil {
				t.Fatal("fixture configuration was rejected")
			}
			client, server := net.Pipe()
			if err := server.SetDeadline(time.Now().Add(connectTimeout)); err != nil {
				t.Fatal("setting fixture deadline failed")
			}
			done := make(chan error, 1)
			go func() { done <- serveIdentityFixture(server, tc.current, tc.session) }()
			t.Cleanup(func() {
				client.Close()
				server.Close()
				if err := <-done; err != nil {
					t.Error("PostgreSQL protocol fixture did not complete")
				}
			})
			config.ConnConfig.DialFunc = func(context.Context, string, string) (net.Conn, error) { return client, nil }
			pool, err := openPool(t.Context(), config)
			if pool != nil {
				pool.Close()
			}
			if err != tc.want || (pool == nil) != (tc.want != nil) {
				t.Fatal("unexpected hosted pool or error sentinel")
			}
		})
	}
}

func serveIdentityFixture(wire net.Conn, current, session string) error {
	backend := pgproto3.NewBackend(wire, wire)
	msg, err := backend.ReceiveStartupMessage()
	if err != nil {
		return err
	}
	if _, ok := msg.(*pgproto3.StartupMessage); !ok {
		return errors.New("expected startup message")
	}
	backend.Send(&pgproto3.AuthenticationOk{})
	backend.Send(&pgproto3.ReadyForQuery{TxStatus: 'I'})
	for {
		if err := backend.Flush(); err != nil {
			return err
		}
		msg, err := backend.Receive()
		if err != nil {
			return err
		}
		switch msg := msg.(type) {
		case *pgproto3.Terminate:
			return nil
		case *pgproto3.Query:
			switch msg.String {
			case "SELECT current_user, session_user":
				if current == "" {
					backend.Send(&pgproto3.ErrorResponse{Severity: "ERROR", Code: "XX000", Message: "synthetic-driver-detail"})
					break
				}
				backend.Send(&pgproto3.RowDescription{Fields: []pgproto3.FieldDescription{
					{Name: []byte("current_user"), DataTypeOID: 19}, {Name: []byte("session_user"), DataTypeOID: 19},
				}})
				backend.Send(&pgproto3.DataRow{Values: [][]byte{[]byte(current), []byte(session)}})
				backend.Send(&pgproto3.CommandComplete{CommandTag: []byte("SELECT 1")})
			case "-- ping":
				backend.Send(&pgproto3.EmptyQueryResponse{})
			default:
				return errors.New("unexpected query")
			}
			backend.Send(&pgproto3.ReadyForQuery{TxStatus: 'I'})
		default:
			return errors.New("unexpected frontend message")
		}
	}
}
