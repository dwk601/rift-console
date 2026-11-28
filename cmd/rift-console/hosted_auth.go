//go:build unix

package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"encoding/binary"
	"net"
	"net/http"
	"net/netip"
	"sync"
	"time"
)

const (
	loginCookie   = "__Host-rift-login"
	sessionCookie = "__Host-rift-session"
	loginTTL      = 15 * time.Minute
	sessionTTL    = 12 * time.Hour
	maxSessions   = 4096

	loginWindow      = time.Minute
	loginPeerBudget  = 10
	loginTotalBudget = 60
)

const (
	tokenSize      = 8 + 32 // timestamp and random nonce
	loginPurpose   = "login"
	sessionPurpose = "session"
)

type authToken [tokenSize]byte

func (t authToken) expires() time.Time {
	return time.Unix(0, int64(binary.BigEndian.Uint64(t[:8])))
}

type hostedAuth struct {
	key [32]byte

	sessionsMu sync.Mutex
	sessions   map[authToken]struct{}
	limiter    loginLimiter
}

func newHostedAuth() *hostedAuth {
	a := &hostedAuth{sessions: make(map[authToken]struct{})}
	rand.Read(a.key[:])
	return a
}

func (a *hostedAuth) mac(purpose string, token authToken) []byte {
	mac := hmac.New(sha256.New, a.key[:])
	mac.Write([]byte(purpose + "\x00"))
	mac.Write(token[:])
	return mac.Sum(nil)
}

func (a *hostedAuth) readToken(r *http.Request, name, purpose string, now time.Time) (authToken, bool) {
	var token authToken
	cookies := r.CookiesNamed(name)
	if len(cookies) != 1 || len(cookies[0].Value) != base64.RawURLEncoding.EncodedLen(tokenSize+sha256.Size) {
		return token, false
	}
	decoded, err := base64.RawURLEncoding.Strict().DecodeString(cookies[0].Value)
	if err != nil || len(decoded) != tokenSize+sha256.Size {
		return token, false
	}
	copy(token[:], decoded[:tokenSize])
	return token, now.Before(token.expires()) && hmac.Equal(decoded[tokenSize:], a.mac(purpose, token))
}

func (a *hostedAuth) setToken(w http.ResponseWriter, name, purpose string, token authToken, now time.Time) {
	cookie := authCookie(name)
	cookie.Value = base64.RawURLEncoding.EncodeToString(append(token[:], a.mac(purpose, token)...))
	cookie.Expires = token.expires().UTC()
	cookie.MaxAge = int(cookie.Expires.Sub(now) / time.Second)
	http.SetCookie(w, cookie)
}

func authCookie(name string) *http.Cookie {
	return &http.Cookie{Name: name, Path: "/", Secure: true, HttpOnly: true, SameSite: http.SameSiteLaxMode}
}

func clearAuthCookie(w http.ResponseWriter, name string) {
	cookie := authCookie(name)
	cookie.MaxAge = -1
	cookie.Expires = time.Unix(1, 0).UTC()
	http.SetCookie(w, cookie)
}

func newAuthToken(expires time.Time) authToken {
	var token authToken
	binary.BigEndian.PutUint64(token[:8], uint64(expires.UnixNano()))
	rand.Read(token[8:])
	return token
}

func (a *hostedAuth) csrf(purpose string, token authToken) string {
	return base64.RawURLEncoding.EncodeToString(a.mac(purpose+"-csrf", token))
}

func (a *hostedAuth) validCSRF(purpose string, token authToken, given string) bool {
	return hmac.Equal([]byte(given), []byte(a.csrf(purpose, token)))
}

func (a *hostedAuth) session(r *http.Request, now time.Time) (authToken, bool) {
	token, ok := a.readToken(r, sessionCookie, sessionPurpose, now)
	if !ok {
		return token, false
	}
	a.sessionsMu.Lock()
	defer a.sessionsMu.Unlock()
	_, ok = a.sessions[token]
	return token, ok
}

func (a *hostedAuth) addSession(token authToken, now time.Time) bool {
	a.sessionsMu.Lock()
	defer a.sessionsMu.Unlock()
	if len(a.sessions) >= maxSessions {
		for existing := range a.sessions {
			if !now.Before(existing.expires()) {
				delete(a.sessions, existing)
			}
		}
	}
	if len(a.sessions) >= maxSessions {
		return false
	}
	a.sessions[token] = struct{}{}
	return true
}

func (a *hostedAuth) endSession(token authToken) {
	a.sessionsMu.Lock()
	defer a.sessionsMu.Unlock()
	delete(a.sessions, token)
}

type loginLimiter struct {
	mu    sync.Mutex
	until time.Time
	peers map[netip.Addr]int
	total int
}

func (l *loginLimiter) take(now time.Time, remoteAddr string) time.Duration {
	// This is the transport peer, not a client-chosen forwarding header.
	host, _, _ := net.SplitHostPort(remoteAddr)
	peer, _ := netip.ParseAddr(host)
	peer = peer.Unmap().WithZone("")
	l.mu.Lock()
	defer l.mu.Unlock()
	if !now.Before(l.until) {
		l.until = now.Add(loginWindow)
		l.peers = make(map[netip.Addr]int)
		l.total = 0
	}
	count := l.peers[peer]
	if l.total >= loginTotalBudget || count >= loginPeerBudget {
		return l.until.Sub(now)
	}
	l.peers[peer] = count + 1
	l.total++
	return 0
}
