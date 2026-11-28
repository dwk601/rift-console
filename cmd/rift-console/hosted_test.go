//go:build unix

package main

import (
	"bufio"
	"errors"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"testing/fstest"
	"time"

	"riftconsole/internal/dbconn"
)

const (
	fixtureUser     = "synthetic-viewer"
	fixturePassword = "synthetic:fixture"
	publicHost      = "rift.example.invalid"
	publicOrigin    = "https://" + publicHost
)

func TestHostedStartupFailsClosed(t *testing.T) {
	t.Setenv("HOME", "")
	t.Setenv("C9_HOSTED_POSTGRES_DSN", "")
	for _, tc := range []struct {
		name, user, password, origin, envOrigin, want string
		dbMissing                                     bool
	}{
		{name: "missing password", user: fixtureUser, origin: publicOrigin, want: "requires valid judge sign-in credentials"},
		{name: "blank password", user: fixtureUser, password: " \t", origin: publicOrigin, want: "requires valid judge sign-in credentials"},
		{name: "missing user", password: fixturePassword, origin: publicOrigin, want: "requires valid judge sign-in credentials"},
		{name: "invalid user", user: "viewer:extra", password: fixturePassword, origin: publicOrigin, want: "requires valid judge sign-in credentials"},
		{name: "missing origin", user: fixtureUser, password: fixturePassword, want: "requires -public-origin"},
		{name: "cleartext origin", user: fixtureUser, password: fixturePassword, origin: "http://" + publicHost, want: "requires -public-origin"},
		{name: "origin with path", user: fixtureUser, password: fixturePassword, origin: publicOrigin + "/ui", want: "requires -public-origin"},
		{name: "origin with userinfo", user: fixtureUser, password: fixturePassword, origin: "https://viewer@" + publicHost, want: "requires -public-origin"},
		{name: "origin with invalid port", user: fixtureUser, password: fixturePassword, origin: publicOrigin + ":99999", want: "port is invalid"},
		{name: "missing hosted database setting", user: fixtureUser, password: fixturePassword, origin: publicOrigin, dbMissing: true},
		{name: "environment origin", user: fixtureUser, password: fixturePassword, envOrigin: publicOrigin, dbMissing: true},
		{name: "invalid environment origin", user: fixtureUser, password: fixturePassword, envOrigin: publicOrigin + "/ui", want: "requires -public-origin"},
		{name: "explicit origin overrides environment", user: fixtureUser, password: fixturePassword, origin: publicOrigin, envOrigin: "invalid", dbMissing: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			t.Setenv("C9_BASIC_AUTH_USER", tc.user)
			t.Setenv("C9_BASIC_AUTH_PASSWORD", tc.password)
			t.Setenv("C9_PUBLIC_ORIGIN", tc.envOrigin)
			err := run(t.Context(), 0, "", true, tc.origin)
			if tc.dbMissing {
				if !errors.Is(err, dbconn.ErrMissingDSN) {
					t.Fatal("hosted startup did not require the hosted database setting")
				}
			} else if err == nil || !strings.Contains(err.Error(), tc.want) {
				t.Fatalf("hosted startup did not report %q", tc.want)
			}
		})
	}
	if err := run(t.Context(), 0, "", false, publicOrigin); err == nil || !strings.Contains(err.Error(), "requires -hosted") {
		t.Fatal("setting a public origin must not implicitly enable hosted mode")
	}
}

func TestHostedOptionsStarRequiresAuth(t *testing.T) {
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	gate, err := loadHostedConfig(publicOrigin)
	if err != nil {
		t.Fatal("valid hosted configuration was rejected")
	}
	srv := newServer(t.Context(), newHandler(nil, nil, nil, gate), true)
	client, wire := net.Pipe()
	defer client.Close()
	defer wire.Close()
	done := make(chan struct{})
	go func() {
		defer close(done)
		_ = srv.Serve(&singleConnListener{wire: wire})
	}()
	defer func() { <-done }()
	if err := client.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
		t.Fatal(err)
	}
	if _, err := io.WriteString(client, "OPTIONS * HTTP/1.1\r\nHost: "+publicHost+"\r\nConnection: close\r\n\r\n"); err != nil {
		t.Fatal(err)
	}
	res, err := http.ReadResponse(bufio.NewReader(client), &http.Request{Method: http.MethodOptions})
	if err != nil {
		t.Fatal(err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusUnauthorized || res.Header.Get("WWW-Authenticate") != "" {
		t.Fatalf("OPTIONS * returned %d without enforcing the auth gate", res.StatusCode)
	}
}

// singleConnListener delivers one in-memory connection without opening a socket.
type singleConnListener struct {
	wire     net.Conn
	accepted bool
}

func (l *singleConnListener) Accept() (net.Conn, error) {
	if l.accepted {
		return nil, net.ErrClosed
	}
	l.accepted = true
	return l.wire, nil
}

func (l *singleConnListener) Addr() net.Addr { return l.wire.LocalAddr() }
func (l *singleConnListener) Close() error   { return nil }

func TestHostedConsoleRoutes(t *testing.T) {
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	files := fstest.MapFS{
		"index.html":    {Data: []byte("synthetic index")},
		"assets/app.js": {Data: []byte("synthetic bundle")},
	}
	const draftPath = "/api/v1/draft/series"
	const reportPath = "/api/v1/catalog?notAllowed=1"
	for _, tc := range []struct {
		name, method, path, host, origin, site, auth, configuredOrigin string
		forwarded, duplicateOrigin                                     bool
		status                                                         int
		body                                                           string
	}{
		{name: "root sign-in", path: "/?next=https://foreign.invalid", status: 200, body: "Judge sign-in"},
		{name: "index alias sign-in", path: "/index.html", status: 200, body: "Judge sign-in"},
		{name: "asset requires auth", path: "/assets/app.js", status: 401},
		{name: "health requires auth", path: "/healthz", status: 401},
		{name: "health requires configured host", path: "/healthz", host: "upstream.example.invalid", auth: "valid", forwarded: true, status: 403},
		{name: "authenticated health", path: "/healthz", auth: "valid", status: 200, body: "ok\n"},
		{name: "health rejects writes", path: "/healthz", method: "POST", auth: "valid", status: 405},
		{name: "api health requires auth", path: "/api/v1/health", status: 401},
		{name: "api health requires configured host", path: "/api/v1/health", host: "upstream.example.invalid", auth: "valid", forwarded: true, status: 403},
		{name: "authenticated api health", path: "/api/v1/health", auth: "valid", status: 200, body: "ok\n"},
		{name: "authenticated same-origin api health", path: "/api/v1/health", origin: publicOrigin, auth: "valid", status: 200, body: "ok\n"},
		{name: "api health rejects foreign origin", path: "/api/v1/health", origin: "https://foreign.invalid", auth: "valid", status: 403, body: "Only same-origin API requests are allowed."},
		{name: "api health rejects writes", path: "/api/v1/health", method: "POST", auth: "valid", status: 405},
		{name: "report requires auth", path: reportPath, status: 401},
		{name: "draft requires auth", method: "POST", path: draftPath, status: 401},
		{name: "unknown route requires auth", path: "/unknown", status: 401},
		{name: "Basic credentials ignored", path: "/api/v1/health", auth: "basic", status: 401, body: `"authentication_required"`},
		{name: "no anonymous OPTIONS", method: "OPTIONS", path: "/api/v1/catalog", status: 401, body: `"authentication_required"`},
		{name: "unrecognized API requires auth", path: "/api/v1/unknown", status: 401, body: `"authentication_required"`},
		{name: "index", path: "/", auth: "valid", status: 200, body: "synthetic index"},
		{name: "asset", path: "/assets/app.js", auth: "valid", status: 200, body: "synthetic bundle"},
		{name: "same-origin report", path: reportPath, origin: publicOrigin, auth: "valid", status: 400, body: `"invalid_query"`},
		{name: "draft from nonbrowser client", method: "DELETE", path: draftPath, auth: "valid", status: 405, body: `"method_not_allowed"`},
		{name: "canonical origin with explicit default authority port", method: "DELETE", path: draftPath, host: publicHost + ":443", origin: publicOrigin, configuredOrigin: publicOrigin + ":443", auth: "valid", status: 405},
		{name: "nondefault HTTPS port", method: "DELETE", path: draftPath, host: publicHost + ":8443", origin: publicOrigin + ":8443", configuredOrigin: publicOrigin + ":8443", auth: "valid", status: 405},
		{name: "unknown route is now visible", path: "/unknown", auth: "valid", status: 404},
		{name: "forwarded host cannot replace authority", path: "/", host: "upstream.example.invalid", auth: "valid", forwarded: true, status: 403},
		{name: "forwarded proto cannot allow cleartext origin", path: reportPath, origin: "http://" + publicHost, auth: "valid", forwarded: true, status: 403},
		{name: "wrong authority port", path: "/", host: publicHost + ":80", auth: "valid", status: 403},
		{name: "wrong origin port", path: reportPath, origin: publicOrigin + ":8443", auth: "valid", status: 403},
		{name: "foreign origin", method: "POST", path: draftPath, origin: "https://foreign.invalid", auth: "valid", status: 403},
		{name: "null origin", path: reportPath, origin: "null", auth: "valid", status: 403},
		{name: "duplicate origins", path: reportPath, origin: publicOrigin, duplicateOrigin: true, auth: "valid", status: 403},
		{name: "cross-site metadata", method: "POST", path: draftPath, origin: publicOrigin, site: "cross-site", auth: "valid", status: 403},
	} {
		t.Run(tc.name, func(t *testing.T) {
			origin := tc.configuredOrigin
			if origin == "" {
				origin = publicOrigin
			}
			gate, err := loadHostedConfig(origin)
			if err != nil {
				t.Fatal("valid hosted configuration was rejected")
			}
			gate.cutoff = time.Now().Add(time.Hour)
			handler := newHandler(nil, files, nil, gate)
			method := tc.method
			if method == "" {
				method = http.MethodGet
			}
			req := httptest.NewRequestWithContext(t.Context(), method, tc.path, nil)
			req.Host = tc.host
			if req.Host == "" {
				req.Host = publicHost
			}
			if tc.origin != "" {
				req.Header.Set("Origin", tc.origin)
			}
			if tc.duplicateOrigin {
				req.Header.Add("Origin", tc.origin)
			}
			if tc.site != "" {
				req.Header.Set("Sec-Fetch-Site", tc.site)
			}
			if tc.forwarded {
				req.Header.Set("X-Forwarded-Host", publicHost)
				req.Header.Set("X-Forwarded-Proto", "https")
				req.Header.Set("Forwarded", "host="+publicHost+";proto=https")
			}
			switch tc.auth {
			case "valid":
				req.AddCookie(signIn(t, handler, gate.authority, gate.origin))
			case "basic":
				req.SetBasicAuth(fixtureUser, fixturePassword)
			}
			res := &hostedRecorder{ResponseRecorder: httptest.NewRecorder()}
			handler.ServeHTTP(res, req)
			if res.Code != tc.status || !strings.Contains(res.Body.String(), tc.body) {
				t.Fatalf("got status %d; want %d with expected response body", res.Code, tc.status)
			}
			if res.Header().Get("WWW-Authenticate") != "" || res.Header().Get("Location") != "" {
				t.Fatal("hosted response challenged or redirected the client")
			}
			if tc.status == 401 && strings.HasPrefix(tc.path, "/api/") && (res.Header().Get("Content-Type") != "application/json" || !strings.Contains(res.Body.String(), `"authentication_required"`)) {
				t.Fatal("unauthorized API response was not JSON")
			}
			if res.Header().Get("Cache-Control") != "no-store" || res.Header().Get("X-Content-Type-Options") != "nosniff" {
				t.Fatal("hosted response was cacheable or omitted nosniff")
			}
		})
	}
}
