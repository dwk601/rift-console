//go:build unix

package main

import (
	"context"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/http/httptest"
	"strconv"
	"strings"
	"testing"
	"testing/fstest"
	"time"
)

const (
	hostRejected   = "Only the loopback server address is allowed."
	originRejected = "Only same-origin API requests are allowed."
)

func TestConsoleRoutes(t *testing.T) {
	files := fstest.MapFS{
		"index.html":      {Data: []byte("<html>Rift Console</html>")},
		"assets/app.js":   {Data: []byte("console.log('loaded')")},
		"not-public.json": {Data: []byte("private")},
	}
	bound := &net.TCPAddr{IP: net.IPv4(127, 0, 0, 1), Port: 8080}
	handler := newHandler(bound, files, nil, nil)
	port := strconv.Itoa(bound.Port)
	ip, local := bound.String(), net.JoinHostPort("localhost", port)
	ipOrigin, localOrigin := "http://"+ip, "http://"+local
	otherPort := strconv.Itoa(bound.Port + 1)
	const draftPath = "/api/v1/draft/series"
	for _, tc := range []struct {
		name, method, path, host, origin, site, forwardedHost string
		status                                                int
		body                                                  string
	}{
		{name: "index", method: "GET", path: "/", status: 200, body: "<html>Rift Console</html>"},
		{name: "bundle", method: "GET", path: "/assets/app.js", status: 200, body: "console.log('loaded')"},
		{name: "no directory listings", method: "GET", path: "/assets", status: 404},
		{name: "no private file", method: "GET", path: "/not-public.json", status: 404},
		{name: "no dot path", method: "GET", path: "/assets/%2e%2e/index.html", status: 404},
		{name: "report route", method: "GET", path: "/api/v1/catalog?notAllowed=1", status: 400, body: `"invalid_query"`},
		{name: "draft route", method: "DELETE", path: draftPath, origin: ipOrigin, site: "same-origin", status: 405, body: `"method_not_allowed"`},
		{name: "unknown API path", method: "GET", path: "/api/unknown", status: 404, body: `"not_found"`},
		{name: "API health alias is hosted only", method: "GET", path: "/api/v1/health", status: 404, body: `"not_found"`},
		{name: "API session is hosted only", method: "GET", path: "/api/v1/session", status: 404, body: `"not_found"`},
		{name: "login submission is hosted only", method: "POST", path: "/auth/login", status: 404},
		{name: "logout submission is hosted only", method: "POST", path: "/auth/logout", status: 404},
		{name: "judge assets are hosted only", method: "GET", path: "/login/login.css", status: 404},
		{name: "literal localhost", method: "GET", path: "/", host: local, status: 200, body: "<html>Rift Console</html>"},
		{name: "literal localhost draft route", method: "DELETE", path: draftPath, host: local, origin: localOrigin, site: "same-origin", status: 405, body: `"method_not_allowed"`},
		{name: "foreign host", method: "GET", path: "/", host: "foreign.invalid", status: 403, body: hostRejected},
		{name: "foreign origin", method: "POST", path: draftPath, origin: "http://foreign.invalid", status: 403, body: originRejected},
		{name: "same-site API request", method: "GET", path: draftPath, site: "same-site", status: 403, body: originRejected},
		{name: "localhost without port", method: "GET", path: "/", host: "localhost", status: 403, body: hostRejected},
		{name: "localhost other port", method: "GET", path: "/", host: "localhost:" + otherPort, status: 403, body: hostRejected},
		{name: "IPv4 other port", method: "GET", path: "/", host: "127.0.0.1:" + otherPort, status: 403, body: hostRejected},
		{name: "localhost lookalike", method: "GET", path: "/", host: "localhost.foreign.invalid:" + port, status: 403, body: hostRejected},
		{name: "uppercase localhost", method: "GET", path: "/", host: strings.ToUpper(local), status: 403, body: hostRejected},
		{name: "forwarded host is not trusted", method: "GET", path: "/", host: "foreign.invalid", forwardedHost: local, status: 403, body: hostRejected},
		{name: "localhost origin on IPv4 host", method: "DELETE", path: draftPath, origin: localOrigin, site: "same-origin", status: 403, body: originRejected},
		{name: "IPv4 origin on localhost host", method: "DELETE", path: draftPath, host: local, origin: ipOrigin, site: "same-origin", status: 403, body: originRejected},
		{name: "localhost origin other port", method: "DELETE", path: draftPath, host: local, origin: "http://localhost:" + otherPort, site: "same-origin", status: 403, body: originRejected},
		{name: "https localhost origin", method: "DELETE", path: draftPath, host: local, origin: "https://" + local, site: "same-origin", status: 403, body: originRejected},
		{name: "null origin", method: "DELETE", path: draftPath, host: local, origin: "null", site: "same-origin", status: 403, body: originRejected},
		{name: "cross-site localhost API request", method: "DELETE", path: draftPath, host: local, origin: localOrigin, site: "cross-site", status: 403, body: originRejected},
	} {
		t.Run(tc.name, func(t *testing.T) {
			req := httptest.NewRequestWithContext(t.Context(), tc.method, "http://"+ip+tc.path, nil)
			if tc.host != "" {
				req.Host = tc.host
			}
			if tc.origin != "" {
				req.Header.Set("Origin", tc.origin)
			}
			if tc.site != "" {
				req.Header.Set("Sec-Fetch-Site", tc.site)
			}
			if tc.forwardedHost != "" {
				req.Header.Set("X-Forwarded-Host", tc.forwardedHost)
			}
			res := httptest.NewRecorder()
			handler.ServeHTTP(res, req)
			if res.Code != tc.status || !strings.Contains(res.Body.String(), tc.body) {
				t.Fatalf("got %d %q; want %d containing %q", res.Code, res.Body, tc.status, tc.body)
			}
			if tc.status != http.StatusForbidden && strings.HasPrefix(tc.path, "/api/") && res.Header().Get("Content-Type") != "application/json" {
				t.Fatal("API response did not have a JSON content type")
			}
		})
	}
}

func TestIndependentLoopbackListeners(t *testing.T) {
	first, err := listen(0, false)
	if err != nil {
		t.Fatal(err)
	}
	serveConsole(t, first, nil)
	second, err := listen(0, false)
	if err != nil {
		t.Fatal(err)
	}
	defer second.Close()
	addr := first.Addr().(*net.TCPAddr)
	if !addr.IP.Equal(net.IPv4(127, 0, 0, 1)) || second.Addr().String() == addr.String() {
		t.Fatalf("expected distinct loopback addresses, got %s and %s", addr, second.Addr())
	}
	if duplicate, err := listen(addr.Port, false); err == nil {
		duplicate.Close()
		t.Fatal("a fixed port must not share an existing listener")
	}
	ctx, cancel := context.WithTimeout(t.Context(), 5*time.Second)
	defer cancel()
	client := &http.Client{Transport: &http.Transport{DisableKeepAlives: true}}
	for route, want := range map[string]string{"/": "text/plain", "/api/v1/not-found": "application/json"} {
		req, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://"+addr.String()+route, nil)
		if err != nil {
			t.Fatal(err)
		}
		res, err := client.Do(req)
		if err != nil {
			t.Fatal(err)
		}
		_, readErr := io.Copy(io.Discard, res.Body)
		res.Body.Close()
		if readErr != nil || res.StatusCode != 404 || !strings.HasPrefix(res.Header.Get("Content-Type"), want) {
			t.Fatalf("API-only %s: got %d %q, read error: %v", route, res.StatusCode, res.Header.Get("Content-Type"), readErr)
		}
	}
}

// serveConsole serves the console handler on ln until the test ends. The pool is nil, so
// the routes under test must answer before any database call.
func serveConsole(t *testing.T, ln net.Listener, files fs.FS) {
	t.Helper()
	srv := &http.Server{Handler: newHandler(ln.Addr().(*net.TCPAddr), files, nil, nil)}
	done := make(chan error, 1)
	go func() { done <- srv.Serve(ln) }()
	t.Cleanup(func() {
		if err := srv.Close(); err != nil {
			t.Error(err)
		}
		if err := <-done; err != http.ErrServerClosed {
			t.Error(err)
		}
	})
}
