//go:build unix

package main

import (
	"bytes"
	"embed"
	"encoding/json"
	"errors"
	"html/template"
	"io"
	"mime"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"time"
)

const maxAuthForm = 8192

//go:embed login/index.html login/login.css login/login.js login/mark.svg
var loginFiles embed.FS

var loginPage = template.Must(template.ParseFS(loginFiles, "login/index.html"))

func (c *hostedConfig) serveGate(w http.ResponseWriter, r *http.Request, next http.Handler, now time.Time) {
	switch r.URL.Path {
	case "/auth/login":
		c.serveLogin(w, r, now)
		return
	case "/auth/logout":
		c.serveLogout(w, r, now)
		return
	case "/login/login.css", "/login/login.js", "/login/mark.svg":
		serveLoginAsset(w, r)
		return
	}

	session, authenticated := c.auth.session(r, now)
	if !authenticated {
		switch p := r.URL.Path; {
		case (p == "/" || p == "/index.html") && (r.Method == http.MethodGet || r.Method == http.MethodHead):
			c.serveLoginPage(w, r, now)
		case p == "/api" || strings.HasPrefix(p, "/api/"):
			judgeError(w, http.StatusUnauthorized, "authentication_required", "Sign in to continue.")
		default:
			http.Error(w, "Authentication required.", http.StatusUnauthorized)
		}
		return
	}
	if r.URL.Path == "/api/v1/session" {
		if !sameOriginRequest(r, c.origin) {
			judgeError(w, http.StatusForbidden, "invalid_origin", "Only same-origin API requests are allowed.")
			return
		}
		if r.Method != http.MethodGet {
			w.Header().Set("Allow", "GET")
			judgeError(w, http.StatusMethodNotAllowed, "method_not_allowed", "Only GET is allowed.")
			return
		}
		judgeJSON(w, http.StatusOK, map[string]any{"hosted": true, "csrf": c.auth.csrf(sessionPurpose, session)})
		return
	}
	// The session lookup can block past the cutoff; never dispatch to the backend after it.
	if !time.Now().Before(c.cutoff) {
		denyExpired(w)
		return
	}
	next.ServeHTTP(w, r)
}

func (c *hostedConfig) serveLoginPage(w http.ResponseWriter, r *http.Request, now time.Time) {
	w.Header().Set("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'none'")
	w.Header().Set("X-Frame-Options", "DENY")
	w.Header().Set("Content-Type", "text/html; charset=utf-8")
	if r.Method == http.MethodHead {
		return
	}
	seed, ok := c.auth.readToken(r, loginCookie, loginPurpose, now)
	if !ok {
		seed = newAuthToken(now.Add(min(loginTTL, c.cutoff.Sub(now))))
		c.auth.setToken(w, loginCookie, loginPurpose, seed, now)
	}
	_ = loginPage.Execute(w, c.auth.csrf(loginPurpose, seed))
}

func serveLoginAsset(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "Only GET and HEAD are allowed.", http.StatusMethodNotAllowed)
		return
	}
	name := strings.TrimPrefix(r.URL.Path, "/login/")
	data, err := loginFiles.ReadFile("login/" + name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	switch name {
	case "login.css":
		w.Header().Set("Content-Type", "text/css; charset=utf-8")
	case "login.js":
		w.Header().Set("Content-Type", "text/javascript; charset=utf-8")
	case "mark.svg":
		w.Header().Set("Content-Type", "image/svg+xml")
	}
	r = r.Clone(r.Context())
	r.Header.Del("If-None-Match")
	http.ServeContent(w, r, name, time.Time{}, bytes.NewReader(data))
}

func (c *hostedConfig) serveLogin(w http.ResponseWriter, r *http.Request, now time.Time) {
	form := c.authForm(w, r, "username", "password", "csrf")
	if form == nil {
		return
	}
	seed, ok := c.auth.readToken(r, loginCookie, loginPurpose, now)
	if !ok || !c.auth.validCSRF(loginPurpose, seed, form.Get("csrf")) {
		judgeError(w, http.StatusForbidden, "invalid_csrf", "Refresh the page and try again.")
		return
	}
	if retry := c.auth.limiter.take(now, r.RemoteAddr); retry > 0 {
		w.Header().Set("Retry-After", strconv.FormatInt(int64((retry+time.Second-1)/time.Second), 10))
		judgeError(w, http.StatusTooManyRequests, "rate_limited", "Too many attempts. Wait a moment before trying again.")
		return
	}
	if !c.matchesCredentials(form.Get("username"), form.Get("password")) {
		judgeError(w, http.StatusUnauthorized, "invalid_credentials", "The username or password is incorrect.")
		return
	}
	token := newAuthToken(now.Add(min(sessionTTL, c.cutoff.Sub(now))))
	if !c.auth.addSession(token, now) {
		judgeError(w, http.StatusServiceUnavailable, "session_unavailable", "Sign-in is temporarily unavailable.")
		return
	}
	if previous, valid := c.auth.session(r, now); valid {
		c.auth.endSession(previous)
	}
	c.auth.setToken(w, sessionCookie, sessionPurpose, token, now)
	clearAuthCookie(w, loginCookie)
	judgeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (c *hostedConfig) serveLogout(w http.ResponseWriter, r *http.Request, now time.Time) {
	form := c.authForm(w, r, "csrf")
	if form == nil {
		return
	}
	token, ok := c.auth.session(r, now)
	if !ok {
		judgeError(w, http.StatusUnauthorized, "authentication_required", "Sign in to continue.")
		return
	}
	if !c.auth.validCSRF(sessionPurpose, token, form.Get("csrf")) {
		judgeError(w, http.StatusForbidden, "invalid_csrf", "Refresh the page and try again.")
		return
	}
	c.auth.endSession(token)
	clearAuthCookie(w, sessionCookie)
	judgeJSON(w, http.StatusOK, map[string]bool{"ok": true})
}

func (c *hostedConfig) authForm(w http.ResponseWriter, r *http.Request, fields ...string) url.Values {
	if r.Method != http.MethodPost {
		w.Header().Set("Allow", "POST")
		judgeError(w, http.StatusMethodNotAllowed, "method_not_allowed", "Only POST is allowed.")
		return nil
	}
	origins, sites := r.Header.Values("Origin"), r.Header.Values("Sec-Fetch-Site")
	if len(origins) != 1 || origins[0] != c.origin || len(sites) > 1 || len(sites) == 1 && sites[0] != "same-origin" {
		judgeError(w, http.StatusForbidden, "invalid_origin", "Only same-origin form submissions are allowed.")
		return nil
	}
	contentTypes := r.Header.Values("Content-Type")
	mediaType, _, err := mime.ParseMediaType(r.Header.Get("Content-Type"))
	if len(contentTypes) != 1 || err != nil || mediaType != "application/x-www-form-urlencoded" {
		judgeError(w, http.StatusUnsupportedMediaType, "invalid_content_type", "Submit a URL-encoded form.")
		return nil
	}
	body, err := io.ReadAll(http.MaxBytesReader(w, r.Body, maxAuthForm))
	var limit *http.MaxBytesError
	if errors.As(err, &limit) {
		judgeError(w, http.StatusRequestEntityTooLarge, "form_too_large", "The form is too large.")
		return nil
	}
	form, parseErr := url.ParseQuery(string(body))
	if err == nil && parseErr == nil && len(form) == len(fields) {
		for _, field := range fields {
			if len(form[field]) != 1 {
				form = nil
				break
			}
		}
		if form != nil {
			return form
		}
	}
	judgeError(w, http.StatusBadRequest, "invalid_form", "The form could not be read.")
	return nil
}

func judgeError(w http.ResponseWriter, status int, code, message string) {
	judgeJSON(w, status, map[string]any{"error": map[string]string{"code": code, "message": message}})
}

func judgeJSON(w http.ResponseWriter, status int, value any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(value)
}
