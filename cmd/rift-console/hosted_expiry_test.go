//go:build unix

package main

import (
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"testing/fstest"
	"testing/synctest"
	"time"
)

type hostedRecorder struct{ *httptest.ResponseRecorder }

func (*hostedRecorder) SetWriteDeadline(time.Time) error { return nil }

func expiryFixture(t *testing.T) *hostedConfig {
	t.Helper()
	gate, err := loadHostedConfig(publicOrigin)
	if err != nil {
		t.Fatal("valid hosted configuration was rejected")
	}
	return gate
}

func TestHostedExpiryBoundary(t *testing.T) {
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	synctest.Test(t, func(t *testing.T) {
		gate := expiryFixture(t)
		if got := gate.cutoff.UTC().Format(time.RFC3339Nano); got != "2027-02-03T23:00:00Z" {
			t.Fatalf("wrong production cutoff: %s", got)
		}
		gate.cutoff = time.Now().Add(time.Second)
		files := fstest.MapFS{"index.html": {Data: []byte("synthetic UI"), ModTime: time.Now()}}
		handler := newHandler(nil, files, nil, gate)
		const api = "/api/v1/catalog?notAllowed=1"
		session := signIn(t, handler, publicHost, publicOrigin)
		call := func(path string, auth bool, wantStatus int, wantBody string) {
			t.Helper()
			req := httptest.NewRequest(http.MethodGet, "https://"+publicHost+path, nil)
			req.Header.Set("If-None-Match", "*")
			if auth {
				req.AddCookie(session)
			}
			res := &hostedRecorder{httptest.NewRecorder()}
			handler.ServeHTTP(res, req)
			if res.Code != wantStatus || !strings.Contains(res.Body.String(), wantBody) {
				t.Fatalf("%s returned %d; want %d with expected body", path, res.Code, wantStatus)
			}
			if res.Header().Get("Cache-Control") != "no-store" || res.Header().Get("Last-Modified") != "" || res.Header().Get("ETag") != "" {
				t.Fatal("hosted response enabled caching or validation")
			}
			if res.Header().Get("WWW-Authenticate") != "" || res.Header().Get("Set-Cookie") != "" {
				t.Fatal("expiry response challenged or minted credentials")
			}
		}
		time.Sleep(time.Second - time.Nanosecond)
		call("/", true, http.StatusOK, "synthetic UI")
		call("/api/v1/health", true, http.StatusOK, "ok\n")
		call("/api/v1/health", false, http.StatusUnauthorized, `"authentication_required"`)
		call("/login/login.css", false, http.StatusOK, "color-scheme")
		call(api, true, http.StatusBadRequest, `"invalid_query"`)
		time.Sleep(time.Nanosecond)
		call("/", true, http.StatusGone, "Hosted access has expired.")
		call("/healthz", true, http.StatusGone, "Hosted access has expired.")
		call("/api/v1/health", true, http.StatusGone, "Hosted access has expired.")
		call("/api/v1/health", false, http.StatusGone, "Hosted access has expired.")
		call("/", false, http.StatusGone, "Hosted access has expired.")
		call("/login/login.css", false, http.StatusGone, "Hosted access has expired.")
		call("/auth/login", false, http.StatusGone, "Hosted access has expired.")
		call(api, true, http.StatusGone, "Hosted access has expired.")
		call(api, false, http.StatusGone, "Hosted access has expired.")
		time.Sleep(time.Nanosecond)
		call(api, true, http.StatusGone, "Hosted access has expired.")
		call("/assets/unknown.js", true, http.StatusGone, "Hosted access has expired.")
	})
}

func TestHostedExpiryDiscardsInFlightResponse(t *testing.T) {
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	synctest.Test(t, func(t *testing.T) {
		gate := expiryFixture(t)
		gate.cutoff = time.Now().Add(time.Second)
		handler := gate.protect(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("X-Synthetic-Payload", "fixture")
			w.WriteHeader(http.StatusOK)
			_, _ = io.WriteString(w, "synthetic early data")
			time.Sleep(time.Second)
			synctest.Wait()
			if r.Context().Err() == nil {
				t.Fatal("in-flight request context was not canceled at expiry")
			}
			_, _ = io.WriteString(w, "synthetic late data")
		}))
		req := httptest.NewRequest(http.MethodGet, "https://"+publicHost+"/api/synthetic", nil)
		req.AddCookie(signIn(t, handler, publicHost, publicOrigin))
		res := &hostedRecorder{httptest.NewRecorder()}
		handler.ServeHTTP(res, req)
		if res.Code != http.StatusGone || res.Body.String() != "Hosted access has expired.\n" || res.Header().Get("X-Synthetic-Payload") != "" || res.Header().Get("Cache-Control") != "no-store" {
			t.Fatal("in-flight response was not replaced cleanly at expiry")
		}
	})
}

func TestHostedBackendNotInvokedPastCutoff(t *testing.T) {
	gate := authFixture(t)
	synctest.Test(t, func(t *testing.T) {
		gate.cutoff = time.Now().Add(time.Hour)
		invoked := 0
		handler := gate.protect(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			invoked++
			_, _ = io.WriteString(w, "synthetic payload")
		}))
		session := signIn(t, handler, publicHost, publicOrigin)
		get := func(cookies ...*http.Cookie) *hostedRecorder {
			req := httptest.NewRequest(http.MethodGet, publicOrigin+"/api/synthetic", nil)
			for _, cookie := range cookies {
				req.AddCookie(cookie)
			}
			res := &hostedRecorder{httptest.NewRecorder()}
			handler.ServeHTTP(res, req)
			return res
		}
		expect := func(res *hostedRecorder, status, runs int) {
			t.Helper()
			if res.Code != status || invoked != runs {
				t.Fatalf("status %d with %d backend runs; want %d with %d", res.Code, invoked, status, runs)
			}
		}
		expect(get(), http.StatusUnauthorized, 0)
		expect(get(session), http.StatusOK, 1)
		time.Sleep(time.Hour - time.Nanosecond)
		expect(get(session), http.StatusOK, 2)
		time.Sleep(time.Nanosecond)
		expect(get(session), http.StatusGone, 2)
		expect(get(), http.StatusGone, 2)
	})
}

// The request is admitted before the cutoff, then stalls in the session store past it. The real clock
// is used because synctest does not treat a goroutine blocked on sync.Mutex as durably blocked.
func TestHostedBackendNotInvokedAfterCutoffInsideGate(t *testing.T) {
	gate := authFixture(t)
	var runs []time.Time
	handler := gate.protect(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		runs = append(runs, time.Now())
		_, _ = io.WriteString(w, "synthetic payload")
	}))
	gate.cutoff = time.Now().Add(time.Hour)
	session := signIn(t, handler, publicHost, publicOrigin)

	cutoff := time.Now().Add(time.Second)
	gate.cutoff = cutoff
	gate.auth.sessionsMu.Lock()
	done := make(chan *hostedRecorder, 1)
	go func() {
		req := httptest.NewRequest(http.MethodGet, publicOrigin+"/api/synthetic", nil)
		req.AddCookie(session)
		res := &hostedRecorder{httptest.NewRecorder()}
		handler.ServeHTTP(res, req)
		done <- res
	}()
	time.Sleep(2 * time.Second)
	gate.auth.sessionsMu.Unlock()
	res := <-done
	for _, at := range runs {
		if !at.Before(cutoff) {
			t.Fatalf("backend ran at %v; want before the cutoff %v", at, cutoff)
		}
	}
	if res.Code != http.StatusGone {
		t.Fatalf("stalled request returned %d; want 410", res.Code)
	}
}

func TestHostedExpiryStopsSlowTransport(t *testing.T) {
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	synctest.Test(t, func(t *testing.T) {
		gate := expiryFixture(t)
		gate.cutoff = time.Now().Add(time.Second)
		files := fstest.MapFS{"index.html": {Data: []byte("synthetic UI")}}
		handler := newHandler(nil, files, nil, gate)
		session := signIn(t, handler, publicHost, publicOrigin)
		srv := newServer(t.Context(), handler, true)
		client, wire := net.Pipe()
		defer client.Close()
		defer wire.Close()
		go func() { _ = srv.Serve(&singleConnListener{wire: wire}) }()
		if _, err := io.WriteString(client, "GET / HTTP/1.1\r\nHost: "+publicHost+"\r\nCookie: "+session.Name+"="+session.Value+"\r\nConnection: close\r\n\r\n"); err != nil {
			t.Fatal("sending synthetic request failed")
		}
		const statusLine = "HTTP/1.1 200 OK\r\n"
		first := make([]byte, len(statusLine))
		if _, err := io.ReadFull(client, first); err != nil || string(first) != statusLine {
			t.Fatal("response did not start before expiry")
		}
		synctest.Wait()
		time.Sleep(time.Second)
		synctest.Wait()
		data, err := io.ReadAll(client)
		if err != nil || len(data) != 0 {
			t.Fatal("slow transport received a response at or after expiry")
		}
	})
}
