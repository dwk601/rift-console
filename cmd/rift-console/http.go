//go:build unix

package main

import (
	"io"
	"io/fs"
	"net"
	"net/http"
	"path"
	"slices"
	"strconv"
	"strings"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"

	"riftconsole/internal/appstore"
	"riftconsole/internal/draftapi"
	"riftconsole/internal/reportapi"
	"riftconsole/internal/reporting"
)

func newHandler(bound *net.TCPAddr, files fs.FS, pool *pgxpool.Pool, hosted *hostedConfig) http.Handler {
	reports := reporting.New(pool)
	report := reportapi.New(reports)
	draft := draftapi.New(appstore.New(pool), reports)
	routes := func(w http.ResponseWriter, r *http.Request, origin string) {
		p := r.URL.Path
		if p == "/api" || strings.HasPrefix(p, "/api/") {
			if !sameOriginRequest(r, origin) {
				http.Error(w, "Only same-origin API requests are allowed.", http.StatusForbidden)
				return
			}
			switch {
			case hosted != nil && p == "/api/v1/health":
				serveHealth(w, r)
			case strings.HasPrefix(p, draftapi.Prefix):
				draft.ServeHTTP(w, r)
			default:
				report.ServeHTTP(w, r)
			}
			return
		}
		serveUI(w, r, files, hosted != nil)
	}
	if hosted != nil {
		return hosted.protect(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
			if r.URL.Path == "/healthz" {
				serveHealth(w, r)
				return
			}
			routes(w, r, hosted.origin)
		}))
	}
	hosts := []string{bound.String(), net.JoinHostPort("localhost", strconv.Itoa(bound.Port))}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Content-Type-Options", "nosniff")
		if !slices.Contains(hosts, r.Host) {
			http.Error(w, "Only the loopback server address is allowed.", http.StatusForbidden)
			return
		}
		routes(w, r, "http://"+r.Host)
	})
}

func serveHealth(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "Only GET and HEAD are allowed.", http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "text/plain; charset=utf-8")
	if r.Method == http.MethodGet {
		_, _ = io.WriteString(w, "ok\n")
	}
}

func sameOriginRequest(r *http.Request, origin string) bool {
	if origins := r.Header.Values("Origin"); len(origins) != 0 && (len(origins) != 1 || origins[0] != origin) {
		return false
	}
	switch r.Header.Get("Sec-Fetch-Site") {
	case "", "none", "same-origin":
		return true
	default:
		return false
	}
}

func serveUI(w http.ResponseWriter, r *http.Request, files fs.FS, hosted bool) {
	name := strings.TrimPrefix(r.URL.Path, "/")
	switch {
	case name == "" || name == "index.html":
		name = "index.html"
	case strings.HasPrefix(name, "assets/") && fs.ValidPath(name):
	default:
		http.NotFound(w, r)
		return
	}
	if files == nil {
		http.NotFound(w, r)
		return
	}
	if r.Method != http.MethodGet && r.Method != http.MethodHead {
		w.Header().Set("Allow", "GET, HEAD")
		http.Error(w, "Only GET and HEAD are allowed.", http.StatusMethodNotAllowed)
		return
	}
	file, err := files.Open(name)
	if err != nil {
		http.NotFound(w, r)
		return
	}
	defer file.Close()
	info, err := file.Stat()
	content, seekable := file.(io.ReadSeeker)
	if err != nil || !info.Mode().IsRegular() || !seekable {
		http.NotFound(w, r)
		return
	}
	modified := info.ModTime()
	if hosted {
		modified = time.Time{}
		r = r.Clone(r.Context())
		r.Header.Del("If-None-Match")
	} else {
		w.Header().Set("Cache-Control", "no-cache")
	}
	http.ServeContent(w, r, path.Base(name), modified, content)
}
