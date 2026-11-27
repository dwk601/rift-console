//go:build unix

package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"errors"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strconv"
	"strings"
	"time"
	"unicode"
)

const basicChallenge = `Basic realm="Rift Console", charset="UTF-8"`

type hostedConfig struct {
	authority, origin string
	defaultHTTPSPort  bool
	user, password    [sha256.Size]byte
	cutoff            time.Time
}

var publicHostname = regexp.MustCompile(`^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$`)

func loadHostedConfig(origin string) (*hostedConfig, error) {
	user, password := os.Getenv("C9_BASIC_AUTH_USER"), os.Getenv("C9_BASIC_AUTH_PASSWORD")
	if strings.TrimSpace(user) == "" || strings.TrimSpace(password) == "" || strings.Contains(user, ":") ||
		strings.ContainsFunc(user, unicode.IsControl) || strings.ContainsFunc(password, unicode.IsControl) {
		return nil, errors.New("hosted mode requires valid Basic auth credentials (C9_BASIC_AUTH_USER and C9_BASIC_AUTH_PASSWORD)")
	}
	if origin == "" {
		origin = os.Getenv("C9_PUBLIC_ORIGIN")
	}
	u, err := url.Parse(origin)
	if err != nil || origin != "https://"+u.Host || len(u.Hostname()) > 253 || !publicHostname.MatchString(u.Hostname()) {
		return nil, errors.New("hosted mode requires -public-origin or C9_PUBLIC_ORIGIN as https://hostname[:port] without a path")
	}
	host, port := u.Hostname(), u.Port()
	if u.Host != host {
		n, err := strconv.ParseUint(port, 10, 16)
		if err != nil || n == 0 || strconv.FormatUint(n, 10) != port {
			return nil, errors.New("hosted public origin port is invalid")
		}
	}
	authority := u.Host
	defaultPort := port == "" || port == "443"
	if defaultPort {
		authority = host
	}
	return &hostedConfig{
		authority: authority, origin: "https://" + authority, defaultHTTPSPort: defaultPort,
		user: sha256.Sum256([]byte(user)), password: sha256.Sum256([]byte(password)),
		cutoff: time.Date(2027, time.February, 3, 23, 0, 0, 0, time.UTC),
	}, nil
}

func (c *hostedConfig) allowsHost(host string) bool {
	return host == c.authority || c.defaultHTTPSPort && host == c.authority+":443"
}

func (c *hostedConfig) authenticates(r *http.Request) bool {
	if len(r.Header.Values("Authorization")) != 1 {
		return false
	}
	user, password, ok := r.BasicAuth()
	if !ok {
		return false
	}
	u, p := sha256.Sum256([]byte(user)), sha256.Sum256([]byte(password))
	return subtle.ConstantTimeCompare(u[:], c.user[:])&subtle.ConstantTimeCompare(p[:], c.password[:]) == 1
}
