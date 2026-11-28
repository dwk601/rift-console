//go:build unix

package main

import (
	"encoding/base64"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"net/url"
	"regexp"
	"strings"
	"testing"
	"testing/fstest"
	"testing/synctest"
	"time"
)

func authFixture(t *testing.T) *hostedConfig {
	t.Helper()
	t.Setenv("C9_BASIC_AUTH_USER", fixtureUser)
	t.Setenv("C9_BASIC_AUTH_PASSWORD", fixturePassword)
	gate := expiryFixture(t)
	gate.cutoff = time.Now().Add(24 * time.Hour)
	return gate
}

func hostedCall(handler http.Handler, req *http.Request) *httptest.ResponseRecorder {
	out := &hostedRecorder{httptest.NewRecorder()}
	handler.ServeHTTP(out, req)
	return out.ResponseRecorder
}

func requestCookie(t *testing.T, res *httptest.ResponseRecorder, name string) *http.Cookie {
	t.Helper()
	for _, c := range res.Result().Cookies() {
		if c.Name == name {
			assertAuthCookie(t, c)
			return c
		}
	}
	t.Fatalf("response %d is missing cookie %s", res.Code, name)
	return nil
}

func assertAuthCookie(t *testing.T, c *http.Cookie) {
	t.Helper()
	if !strings.HasPrefix(c.Name, "__Host-") || !c.Secure || !c.HttpOnly || c.SameSite != http.SameSiteLaxMode || c.Path != "/" || c.Domain != "" {
		t.Fatalf("cookie %s lacks host-only Secure, HttpOnly, SameSite=Lax scope", c.Name)
	}
}

var loginTokenPattern = regexp.MustCompile(`name="csrf" value="([a-zA-Z0-9_-]{43})"`)

func loginForm(t *testing.T, handler http.Handler, host string) (*http.Cookie, url.Values) {
	t.Helper()
	res := hostedCall(handler, httptest.NewRequest("GET", "https://"+host+"/?next=//foreign.invalid", nil))
	match := loginTokenPattern.FindStringSubmatch(res.Body.String())
	if res.Code != http.StatusOK || match == nil || res.Header().Get("Location") != "" || strings.Contains(res.Body.String(), "foreign.invalid") {
		t.Fatalf("expected a sign-in form with a CSRF token and no redirect; status %d", res.Code)
	}
	return requestCookie(t, res, loginCookie), url.Values{
		"username": {fixtureUser}, "password": {fixturePassword}, "csrf": {match[1]},
	}
}

func authPost(host, origin, path, body string, cookies ...*http.Cookie) *http.Request {
	req := httptest.NewRequest("POST", "https://"+host+path, strings.NewReader(body))
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded; charset=UTF-8")
	if origin != "" {
		req.Header.Set("Origin", origin)
	}
	for _, cookie := range cookies {
		req.AddCookie(cookie)
	}
	return req
}

func signIn(t *testing.T, handler http.Handler, host, origin string) *http.Cookie {
	t.Helper()
	seed, form := loginForm(t, handler, host)
	res := hostedCall(handler, authPost(host, origin, "/auth/login?next=//foreign.invalid", form.Encode(), seed))
	if res.Code != http.StatusOK || res.Header().Get("Content-Type") != "application/json" || res.Body.String() != "{\"ok\":true}\n" || res.Header().Get("Location") != "" {
		t.Fatalf("sign-in did not complete in place: %d", res.Code)
	}
	if cleared := requestCookie(t, res, loginCookie); cleared.MaxAge != -1 || cleared.Value != "" {
		t.Fatal("sign-in did not clear the CSRF cookie")
	}
	return requestCookie(t, res, sessionCookie)
}

func apiSession(handler http.Handler, cookies ...*http.Cookie) *httptest.ResponseRecorder {
	req := httptest.NewRequest("GET", publicOrigin+"/api/v1/session", nil)
	for _, cookie := range cookies {
		req.AddCookie(cookie)
	}
	return hostedCall(handler, req)
}

func sessionCSRF(t *testing.T, handler http.Handler, cookie *http.Cookie) string {
	t.Helper()
	res := apiSession(handler, cookie)
	var payload struct {
		Hosted bool
		CSRF   string
	}
	if res.Code != http.StatusOK || res.Header().Get("Content-Type") != "application/json" || json.Unmarshal(res.Body.Bytes(), &payload) != nil || !payload.Hosted || len(payload.CSRF) != 43 || res.Header().Get("Set-Cookie") != "" {
		t.Fatalf("session endpoint did not return hosted CSRF without extending expiry: %d", res.Code)
	}
	return payload.CSRF
}

func TestPublicJudgePageAndAssetAllowlist(t *testing.T) {
	gate := authFixture(t)
	files := fstest.MapFS{
		"index.html": {Data: []byte("private fixture")}, "assets/app.js": {Data: []byte("private fixture")},
		"assets/champions/fixture.png": {Data: []byte("private fixture")}, "assets/assets-index.json": {Data: []byte("private fixture")},
		"assets/app.js.map": {Data: []byte("private fixture")}, "assets/fixture.csv": {Data: []byte("private fixture")},
		"assets/fixture.parquet": {Data: []byte("private fixture")}, "data/fixture.json": {Data: []byte("private fixture")},
		"login/private.txt": {Data: []byte("private fixture")}, "login/login.css": {Data: []byte("private fixture")},
	}
	handler := newHandler(nil, files, nil, gate)
	for _, tc := range []struct{ path, mime, text string }{
		{"/", "text/html; charset=utf-8", "GRID license notice"},
		{"/login/login.css", "text/css; charset=utf-8", "color-scheme: dark"},
		{"/login/login.js", "text/javascript; charset=utf-8", "window.location.reload()"},
		{"/login/mark.svg", "image/svg+xml", "<svg"},
	} {
		for _, method := range []string{"GET", "HEAD"} {
			req := httptest.NewRequest(method, publicOrigin+tc.path, nil)
			req.Header.Set("If-None-Match", "*")
			res := hostedCall(handler, req)
			headers := res.Header()
			if res.Code != 200 || headers.Get("Content-Type") != tc.mime || headers.Get("Cache-Control") != "no-store" || headers.Get("X-Content-Type-Options") != "nosniff" || headers.Get("Referrer-Policy") != "no-referrer" || headers.Get("ETag") != "" || headers.Get("Last-Modified") != "" {
				t.Errorf("%s %s: unexpected status or headers", method, tc.path)
			}
			if method == "GET" && !strings.Contains(res.Body.String(), tc.text) || method == "HEAD" && res.Body.Len() != 0 {
				t.Errorf("%s %s: unexpected body", method, tc.path)
			}
			if tc.path == "/" && (!strings.Contains(headers.Get("Content-Security-Policy"), "frame-ancestors 'none'") || headers.Get("X-Frame-Options") != "DENY" || strings.Contains(res.Body.String(), "/assets/")) {
				t.Fatal("sign-in page is frameable or references protected assets")
			}
		}
	}
	for _, path := range []string{"/assets/app.js", "/assets/champions/fixture.png", "/assets/assets-index.json", "/assets/app.js.map", "/assets/fixture.csv", "/assets/fixture.parquet", "/data/fixture.json", "/login/", "/login/private.txt", "/login/index.html", "/login/%2e%2e/assets/app.js", "/login/login.css/extra"} {
		res := hostedCall(handler, httptest.NewRequest("GET", publicOrigin+path, nil))
		if res.Code != 401 || strings.Contains(res.Body.String(), "private fixture") || res.Header().Get("Set-Cookie") != "" {
			t.Errorf("%s: path escaped the public asset allowlist", path)
		}
	}
	res := hostedCall(handler, httptest.NewRequest("POST", publicOrigin+"/login/login.css", nil))
	if res.Code != 405 || res.Header().Get("Allow") != "GET, HEAD" {
		t.Fatal("public login asset accepted POST")
	}
}

func TestHostedAuthRejectsInvalidSubmissions(t *testing.T) {
	gate := authFixture(t)
	handler := newHandler(nil, nil, nil, gate)
	seed, form := loginForm(t, handler, publicHost)
	otherSeed, _ := loginForm(t, handler, publicHost)
	session := signIn(t, handler, publicHost, publicOrigin)
	logoutForm := url.Values{"csrf": {sessionCSRF(t, handler, session)}}.Encode()
	for _, path := range []string{"/auth/login", "/auth/logout"} {
		body, cookie := form.Encode(), seed
		if path == "/auth/logout" {
			body, cookie = logoutForm, session
		}
		for _, tc := range []struct {
			name, code string
			status     int
			change     func(*http.Request)
		}{
			{"method", "method_not_allowed", 405, func(r *http.Request) { r.Method = "GET" }},
			{"missing origin", "invalid_origin", 403, func(r *http.Request) { r.Header.Del("Origin") }},
			{"foreign origin", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Origin", "https://foreign.invalid") }},
			{"null origin", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Origin", "null") }},
			{"cleartext origin", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Origin", "http://"+publicHost) }},
			{"wrong origin port", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Origin", publicOrigin+":80") }},
			{"multiple origins", "invalid_origin", 403, func(r *http.Request) { r.Header.Add("Origin", publicOrigin) }},
			{"same site", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Sec-Fetch-Site", "same-site") }},
			{"cross site", "invalid_origin", 403, func(r *http.Request) { r.Header.Set("Sec-Fetch-Site", "cross-site") }},
			{"multiple fetch sites", "invalid_origin", 403, func(r *http.Request) { r.Header["Sec-Fetch-Site"] = []string{"same-origin", "cross-site"} }},
			{"JSON", "invalid_content_type", 415, func(r *http.Request) { r.Header.Set("Content-Type", "application/json") }},
			{"duplicate content type", "invalid_content_type", 415, func(r *http.Request) { r.Header.Add("Content-Type", "application/x-www-form-urlencoded") }},
		} {
			t.Run(path+"/"+tc.name, func(t *testing.T) {
				req := authPost(publicHost, publicOrigin, path, body, cookie)
				tc.change(req)
				assertAuthError(t, hostedCall(handler, req), tc.status, tc.code)
			})
		}
		for _, tc := range []struct {
			body, code string
			status     int
		}{
			{"", "invalid_form", 400}, {body + "&csrf=extra", "invalid_form", 400}, {body + "&next=https://foreign.invalid", "invalid_form", 400},
			{strings.Replace(body, "csrf=", "csrf=%zz", 1), "invalid_form", 400}, {strings.Repeat("x", maxAuthForm+1), "form_too_large", 413},
			{strings.Replace(body, "csrf=", "csrf=invalid", 1), "invalid_csrf", 403},
		} {
			req := authPost(publicHost, publicOrigin, path+"?"+body, tc.body, cookie)
			assertAuthError(t, hostedCall(handler, req), tc.status, tc.code)
		}
	}
	for _, cookies := range [][]*http.Cookie{nil, {otherSeed}, {seed, seed}} {
		assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), cookies...)), 403, "invalid_csrf")
	}
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/logout", logoutForm)), 401, "authentication_required")
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/logout", logoutForm, signIn(t, handler, publicHost, publicOrigin))), 403, "invalid_csrf")
	assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/logout", url.Values{"csrf": {form.Get("csrf")}}.Encode(), session)), 403, "invalid_csrf")
	_ = sessionCSRF(t, handler, session)
}

func assertAuthError(t *testing.T, res *httptest.ResponseRecorder, status int, code string) {
	t.Helper()
	if res.Code != status || res.Header().Get("Content-Type") != "application/json" || !strings.Contains(res.Body.String(), `"code":"`+code+`"`) || res.Header().Get("Set-Cookie") != "" || res.Header().Get("WWW-Authenticate") != "" || res.Header().Get("Location") != "" || res.Header().Get("Cache-Control") != "no-store" {
		t.Fatalf("expected JSON %d %s without cookies, challenge, or redirect; got %d", status, code, res.Code)
	}
}

func TestHostedLoginRateLimitAndGenericErrors(t *testing.T) {
	gate := authFixture(t)
	synctest.Test(t, func(t *testing.T) {
		gate.cutoff = time.Now().Add(24 * time.Hour)
		handler := newHandler(nil, nil, nil, gate)
		seed, form := loginForm(t, handler, publicHost)
		attempt := func(i int, username, password string) *httptest.ResponseRecorder {
			form.Set("username", username)
			form.Set("password", password)
			req := authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed)
			req.RemoteAddr = fmt.Sprintf("192.0.2.10:%d", 1000+i)
			req.Header.Set("X-Forwarded-For", fmt.Sprintf("198.51.100.%d", i+1))
			return hostedCall(handler, req)
		}
		wrongUser := attempt(0, "wrong-user", fixturePassword)
		wrongPassword := attempt(1, fixtureUser, "wrong-password")
		assertAuthError(t, wrongUser, 401, "invalid_credentials")
		assertAuthError(t, wrongPassword, 401, "invalid_credentials")
		if wrongUser.Body.String() != wrongPassword.Body.String() || strings.Contains(wrongUser.Body.String(), fixtureUser) || strings.Contains(wrongUser.Body.String(), fixturePassword) {
			t.Fatal("credential failures were not generic")
		}
		for i := 2; i < loginPeerBudget; i++ {
			assertAuthError(t, attempt(i, fixtureUser, "wrong"), 401, "invalid_credentials")
		}
		blocked := attempt(loginPeerBudget, fixtureUser, fixturePassword)
		assertAuthError(t, blocked, 429, "rate_limited")
		if blocked.Header().Get("Retry-After") != "60" {
			t.Fatal("rate limit missing a usable Retry-After")
		}
		time.Sleep(loginWindow)
		if res := attempt(loginPeerBudget+1, fixtureUser, fixturePassword); res.Code != 200 {
			t.Fatalf("rate limit did not reset: %d", res.Code)
		}
	})
}

func TestHostedLimiterCapsTotalAndTrackedPeers(t *testing.T) {
	var l loginLimiter
	now := time.Now()
	for i := range loginTotalBudget * 2 {
		retry := l.take(now, fmt.Sprintf("[2001:db8::%x]:8080", i+1))
		if (retry > 0) != (i >= loginTotalBudget) {
			t.Fatal("global limiter did not cap distributed attempts")
		}
	}
	if len(l.peers) != loginTotalBudget || l.take(now.Add(loginWindow), "192.0.2.10:8080") != 0 || len(l.peers) != 1 {
		t.Fatal("limiter did not cap and reset stored peer state")
	}
}

func TestHostedSessionLogoutTamperingAndRestart(t *testing.T) {
	gate := authFixture(t)
	handler := newHandler(nil, nil, nil, gate)
	first := signIn(t, handler, publicHost, publicOrigin)
	second := signIn(t, handler, publicHost, publicOrigin)
	seed, _ := loginForm(t, handler, publicHost)
	csrf := sessionCSRF(t, handler, first)
	if first.Value == second.Value || csrf == sessionCSRF(t, handler, second) || first.Expires.After(time.Now().Add(sessionTTL)) || first.MaxAge > int(sessionTTL/time.Second) {
		t.Fatal("sessions are not unique, independently CSRF bound, and time limited")
	}
	decoded, _ := base64.RawURLEncoding.DecodeString(first.Value)
	for _, offset := range []int{0, 8, len(decoded) - 1} {
		decoded[offset] ^= 1
		copyCookie := *first
		copyCookie.Value = base64.RawURLEncoding.EncodeToString(decoded)
		assertAuthError(t, apiSession(handler, &copyCookie), 401, "authentication_required")
		decoded[offset] ^= 1
	}
	assertAuthError(t, apiSession(handler, first, first), 401, "authentication_required")
	seed.Name = sessionCookie
	assertAuthError(t, apiSession(handler, seed), 401, "authentication_required")
	restarted := newHandler(nil, nil, nil, authFixture(t))
	assertAuthError(t, apiSession(restarted, first), 401, "authentication_required")

	req := httptest.NewRequest("GET", publicOrigin+"/api/v1/session", nil)
	req.Header.Set("Origin", "https://foreign.invalid")
	req.AddCookie(first)
	assertAuthError(t, hostedCall(handler, req), 403, "invalid_origin")
	req = httptest.NewRequest("POST", publicOrigin+"/api/v1/session", nil)
	req.AddCookie(first)
	assertAuthError(t, hostedCall(handler, req), 405, "method_not_allowed")

	logout := authPost(publicHost, publicOrigin, "/auth/logout", url.Values{"csrf": {csrf}}.Encode(), first)
	logout.Header.Set("Sec-Fetch-Site", "same-origin")
	res := hostedCall(handler, logout)
	if res.Code != 200 || res.Header().Get("Content-Type") != "application/json" || res.Body.String() != "{\"ok\":true}\n" {
		t.Fatalf("logout failed: %d", res.Code)
	}
	if cleared := requestCookie(t, res, sessionCookie); cleared.MaxAge != -1 || cleared.Value != "" || !cleared.Expires.Before(time.Now()) {
		t.Fatal("logout did not clear the browser cookie")
	}
	assertAuthError(t, apiSession(handler, first), 401, "authentication_required")
	_ = sessionCSRF(t, handler, second)
}

func TestHostedSessionStoreIsBoundedAndReclaimsExpiredEntries(t *testing.T) {
	auth := newHostedAuth()
	now := time.Now()
	for range maxSessions {
		if !auth.addSession(newAuthToken(now.Add(time.Minute)), now) {
			t.Fatal("session store filled before its bound")
		}
	}
	newSession := newAuthToken(now.Add(2 * time.Minute))
	if auth.addSession(newSession, now) || len(auth.sessions) != maxSessions {
		t.Fatal("session store grew beyond its bound")
	}
	if !auth.addSession(newSession, now.Add(time.Minute)) || len(auth.sessions) != 1 {
		t.Fatal("session store did not reclaim expired entries")
	}
}

func TestHostedCookieExpiration(t *testing.T) {
	gate := authFixture(t)
	synctest.Test(t, func(t *testing.T) {
		gate.cutoff = time.Now().Add(24 * time.Hour)
		handler := newHandler(nil, nil, nil, gate)
		started := time.Now()
		session := signIn(t, handler, publicHost, publicOrigin)
		if !session.Expires.Equal(started.Add(sessionTTL)) {
			t.Fatal("session lifetime is not twelve hours")
		}
		seed, form := loginForm(t, handler, publicHost)
		if !seed.Expires.Equal(started.Add(loginTTL)) {
			t.Fatal("login CSRF lifetime is not fifteen minutes")
		}
		time.Sleep(loginTTL)
		assertAuthError(t, hostedCall(handler, authPost(publicHost, publicOrigin, "/auth/login", form.Encode(), seed)), 403, "invalid_csrf")
		time.Sleep(sessionTTL - loginTTL - time.Nanosecond)
		_ = sessionCSRF(t, handler, session)
		time.Sleep(time.Nanosecond)
		assertAuthError(t, apiSession(handler, session), 401, "authentication_required")

		gate.cutoff = time.Now().Add(30 * time.Second)
		short := signIn(t, handler, publicHost, publicOrigin)
		if !short.Expires.Equal(gate.cutoff) || short.MaxAge != 30 {
			t.Fatal("session cookie was not capped by the hosted deadline")
		}
	})
}
