//go:build unix

package main

import (
	"encoding/base64"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"strings"
	"testing"
	"testing/synctest"
	"time"
)

func TestHostedPolicyValuesArePinned(t *testing.T) {
	for _, pin := range []struct {
		name      string
		got, want any
	}{
		{"session lifetime", sessionTTL, 12 * time.Hour},
		{"login CSRF lifetime", loginTTL, 15 * time.Minute},
		{"login budget window", loginWindow, time.Minute},
		{"per-peer login budget", loginPeerBudget, 10},
		{"global login budget", loginTotalBudget, 60},
		{"login cookie name", loginCookie, "__Host-rift-login"},
		{"session cookie name", sessionCookie, "__Host-rift-session"},
	} {
		if pin.got != pin.want {
			t.Errorf("%s = %v; want %v", pin.name, pin.got, pin.want)
		}
	}
}

func TestHostedCookieLifetimesAreCappedAtCutoff(t *testing.T) {
	for _, tc := range []struct {
		name                   string
		untilCutoff            time.Duration
		wantLogin, wantSession time.Duration
	}{
		{"thirty seconds", 30 * time.Second, 30 * time.Second, 30 * time.Second},
		{"just under login lifetime", 15*time.Minute - time.Second, 15*time.Minute - time.Second, 15*time.Minute - time.Second},
		{"exactly login lifetime", 15 * time.Minute, 15 * time.Minute, 15 * time.Minute},
		{"one hour", time.Hour, 15 * time.Minute, time.Hour},
		{"just under session lifetime", 12*time.Hour - time.Second, 15 * time.Minute, 12*time.Hour - time.Second},
		{"exactly session lifetime", 12 * time.Hour, 15 * time.Minute, 12 * time.Hour},
		{"after session lifetime", 13 * time.Hour, 15 * time.Minute, 12 * time.Hour},
	} {
		t.Run(tc.name, func(t *testing.T) {
			gate := authFixture(t)
			synctest.Test(t, func(t *testing.T) {
				start := time.Now()
				gate.cutoff = start.Add(tc.untilCutoff)
				handler := newHandler(nil, nil, nil, gate)
				seed, _ := loginForm(t, handler, publicHost)
				if want := start.Add(tc.wantLogin); !seed.Expires.Equal(want) || seed.MaxAge != int(tc.wantLogin/time.Second) {
					t.Fatalf("login CSRF cookie expires %v (max-age %d); want %v", seed.Expires, seed.MaxAge, want)
				}
				session := signIn(t, handler, publicHost, publicOrigin)
				if want := start.Add(tc.wantSession); !session.Expires.Equal(want) || session.MaxAge != int(tc.wantSession/time.Second) {
					t.Fatalf("session cookie expires %v (max-age %d); want %v", session.Expires, session.MaxAge, want)
				}
			})
		})
	}
}

func TestHostedRepeatLoginRevokesPresentedSession(t *testing.T) {
	gate := authFixture(t)
	handler := newHandler(nil, nil, nil, gate)
	previous := signIn(t, handler, publicHost, publicOrigin)

	seed, form := loginForm(t, handler, publicHost)
	res := hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed, previous))
	if res.Code != http.StatusOK || res.Body.String() != "{\"ok\":true}\n" {
		t.Fatalf("repeat sign-in did not complete: %d", res.Code)
	}
	fresh := requestCookie(t, res, sessionCookie)
	if fresh.Value == previous.Value {
		t.Fatal("repeat sign-in kept the presented session token")
	}
	assertAuthError(t, apiSession(handler, previous), http.StatusUnauthorized, "authentication_required")
	_ = sessionCSRF(t, handler, fresh)

	// A rejected repeat attempt must not revoke the session it carries.
	seed, form = loginForm(t, handler, publicHost)
	form.Set("password", fixturePassword+" wrong")
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed, fresh)), http.StatusUnauthorized, "invalid_credentials")
	_ = sessionCSRF(t, handler, fresh)
}

func TestHostedCookiesAreBoundToTheirPurpose(t *testing.T) {
	gate := authFixture(t)
	handler := newHandler(nil, nil, nil, gate)
	session := signIn(t, handler, publicHost, publicOrigin)
	seed, form := loginForm(t, handler, publicHost)

	decoded, err := base64.RawURLEncoding.DecodeString(session.Value)
	if err != nil {
		t.Fatal("session cookie is not base64url")
	}
	var token authToken
	copy(token[:], decoded)

	outputs := map[string]string{
		"login MAC":    string(gate.auth.mac(loginPurpose, token)),
		"session MAC":  string(gate.auth.mac(sessionPurpose, token)),
		"login CSRF":   gate.auth.csrf(loginPurpose, token),
		"session CSRF": gate.auth.csrf(sessionPurpose, token),
	}
	seen := make(map[string]string, len(outputs))
	for label, value := range outputs {
		if other, dup := seen[value]; dup {
			t.Fatalf("%s equals %s for the same token", label, other)
		}
		seen[value] = label
	}

	// The session token replayed as the login cookie, with the login CSRF for the same bytes, is rejected.
	asLogin := *session
	asLogin.Name = loginCookie
	replay := url.Values{"username": {fixtureUser}, "password": {fixturePassword}, "csrf": {gate.auth.csrf(loginPurpose, token)}}
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", replay.Encode(), &asLogin)), http.StatusForbidden, "invalid_csrf")

	// The login seed replayed as the session cookie is rejected.
	asSession := *seed
	asSession.Name = sessionCookie
	assertAuthError(t, apiSession(handler, &asSession), http.StatusUnauthorized, "authentication_required")

	// Each CSRF value is accepted only by the form it was issued for.
	crossed := url.Values{"username": {fixtureUser}, "password": {fixturePassword}, "csrf": {sessionCSRF(t, handler, session)}}
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", crossed.Encode(), seed)), http.StatusForbidden, "invalid_csrf")
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/logout", url.Values{"csrf": {form.Get("csrf")}}.Encode(), session)), http.StatusForbidden, "invalid_csrf")

	_ = sessionCSRF(t, handler, session)
}

func TestHostedStartupKeysAreIndependent(t *testing.T) {
	first, second := authFixture(t), authFixture(t)
	if first.auth.key == second.auth.key {
		t.Fatal("two startups share one cookie key")
	}
	firstHandler, secondHandler := newHandler(nil, nil, nil, first), newHandler(nil, nil, nil, second)
	session := signIn(t, firstHandler, publicHost, publicOrigin)
	seed, form := loginForm(t, secondHandler, publicHost)

	assertAuthError(t, apiSession(secondHandler, session), http.StatusUnauthorized, "authentication_required")
	assertAuthError(t, hostedCall(firstHandler, authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed)), http.StatusForbidden, "invalid_csrf")
	_ = sessionCSRF(t, firstHandler, session)
	_ = signIn(t, secondHandler, publicHost, publicOrigin)
}

func TestHostedLoginRateLimitAndGenericErrors(t *testing.T) {
	gate := authFixture(t)
	synctest.Test(t, func(t *testing.T) {
		gate.cutoff = time.Now().Add(24 * time.Hour)
		handler := newHandler(nil, nil, nil, gate)
		seed, form := loginForm(t, handler, publicHost)
		attempt := func(remote, forwarded, username, password string) *httptest.ResponseRecorder {
			form.Set("username", username)
			form.Set("password", password)
			req := authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed)
			req.RemoteAddr = remote
			if forwarded != "" {
				req.Header.Set("X-Forwarded-For", forwarded)
			}
			return hostedCall(handler, req)
		}
		// Changing ports and forwarding headers cannot give the same transport peer a new budget.
		forwardedAttempt := func(i int, username, password string) *httptest.ResponseRecorder {
			return attempt(fmt.Sprintf("192.0.2.10:%d", 1000+i), fmt.Sprintf("198.51.100.%d", i+1), username, password)
		}
		wrongUser := forwardedAttempt(0, "wrong-user", fixturePassword)
		wrongPassword := forwardedAttempt(1, fixtureUser, "wrong-password")
		assertAuthError(t, wrongUser, http.StatusUnauthorized, "invalid_credentials")
		assertAuthError(t, wrongPassword, http.StatusUnauthorized, "invalid_credentials")
		if wrongUser.Body.String() != wrongPassword.Body.String() || strings.Contains(wrongUser.Body.String(), fixtureUser) || strings.Contains(wrongUser.Body.String(), fixturePassword) {
			t.Fatal("credential failures were not generic")
		}
		for i := 2; i < 9; i++ {
			assertAuthError(t, forwardedAttempt(i, fixtureUser, "wrong"), http.StatusUnauthorized, "invalid_credentials")
		}
		assertAuthError(t, attempt("192.0.2.10:1009", "", fixtureUser, "wrong"), http.StatusUnauthorized, "invalid_credentials")
		assertBlocked := func(res *httptest.ResponseRecorder, wantRetry string) {
			t.Helper()
			assertAuthError(t, res, http.StatusTooManyRequests, "rate_limited")
			if got := res.Header().Get("Retry-After"); got != wantRetry {
				t.Fatalf("Retry-After = %q; want %q", got, wantRetry)
			}
		}
		assertBlocked(forwardedAttempt(10, fixtureUser, fixturePassword), "60")
		// An IPv4-mapped IPv6 address shares the budget; Retry-After rounds the remainder up.
		blocked := func(wantRetry string) {
			t.Helper()
			assertBlocked(attempt("[::ffff:192.0.2.10]:2000", "", fixtureUser, fixturePassword), wantRetry)
		}
		blocked("60")
		assertAuthError(t, attempt("192.0.2.11:3000", "", fixtureUser, "wrong"), http.StatusUnauthorized, "invalid_credentials")
		time.Sleep(750 * time.Millisecond)
		blocked("60")
		time.Sleep(57750 * time.Millisecond)
		blocked("2")
		time.Sleep(750 * time.Millisecond)
		blocked("1")
		time.Sleep(749999999 * time.Nanosecond)
		blocked("1")
		time.Sleep(time.Nanosecond)
		if res := forwardedAttempt(11, fixtureUser, fixturePassword); res.Code != http.StatusOK {
			t.Fatalf("window did not reset at one minute: %d", res.Code)
		}
	})
}

func limiterAllows(t *testing.T, l *loginLimiter, now time.Time, remote string) {
	t.Helper()
	if retry := l.take(now, remote); retry != 0 {
		t.Fatalf("%s blocked for %v; want allowed", remote, retry)
	}
}

func limiterBlocks(t *testing.T, l *loginLimiter, now time.Time, remote string, wantRetry time.Duration) {
	t.Helper()
	if retry := l.take(now, remote); retry != wantRetry {
		t.Fatalf("%s retry %v; want %v", remote, retry, wantRetry)
	}
}

func TestLoginLimiterPerPeerAndGlobalBudgets(t *testing.T) {
	var l loginLimiter
	now := time.Unix(1_900_000_000, 0)
	for range 10 {
		limiterAllows(t, &l, now, "192.0.2.10:1000")
	}
	limiterBlocks(t, &l, now, "192.0.2.10:1001", time.Minute)
	for peer := 11; peer <= 15; peer++ {
		for range 10 {
			limiterAllows(t, &l, now, fmt.Sprintf("192.0.2.%d:1000", peer))
		}
	}
	limiterBlocks(t, &l, now, "192.0.2.200:1000", time.Minute)
	limiterBlocks(t, &l, now, "192.0.2.10:1002", time.Minute)
	limiterAllows(t, &l, now.Add(time.Minute), "192.0.2.200:1000")
}

func TestLoginLimiterKeysPeersByNormalizedAddress(t *testing.T) {
	var l loginLimiter
	now := time.Unix(1_900_000_000, 0)
	for _, forms := range [][]string{
		{"[::ffff:192.0.2.20]:1000", "192.0.2.20:1001", "[::ffff:c000:214]:1002"},
		{"[fe80::1%en0]:1000", "[fe80::1]:1001"},
	} {
		for i := range 10 {
			limiterAllows(t, &l, now, forms[i%len(forms)])
		}
		for _, remote := range forms {
			limiterBlocks(t, &l, now, remote, time.Minute)
		}
	}
	limiterAllows(t, &l, now, "192.0.2.21:1000")
	limiterAllows(t, &l, now, "[2001:db8::20]:1000")
}
