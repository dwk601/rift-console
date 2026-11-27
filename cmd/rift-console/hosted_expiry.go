//go:build unix

package main

import (
	"bytes"
	"context"
	"errors"
	"maps"
	"net/http"
	"time"
)

const maxHostedBody = 16 << 20

func (c *hostedConfig) protect(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("X-Content-Type-Options", "nosniff")
		w.Header().Set("Cache-Control", "no-store")
		if !c.allowsHost(r.Host) {
			http.Error(w, "Only the configured public authority is allowed.", http.StatusForbidden)
			return
		}
		if !c.authenticates(r) {
			w.Header().Set("WWW-Authenticate", basicChallenge)
			http.Error(w, "Authentication required.", http.StatusUnauthorized)
			return
		}
		started := time.Now()
		if !started.Before(c.cutoff) {
			denyExpired(w)
			return
		}

		ctx, cancel := context.WithDeadline(r.Context(), c.cutoff)
		defer cancel()
		out := &hostedResponse{header: w.Header().Clone()}
		next.ServeHTTP(out, r.WithContext(ctx))
		if !time.Now().Before(c.cutoff) || errors.Is(ctx.Err(), context.DeadlineExceeded) {
			denyExpired(w)
			return
		}
		if out.overflow {
			http.Error(w, "Hosted response is too large.", http.StatusServiceUnavailable)
			return
		}

		// net/http may flush after the handler returns; keep the deadline on the transport.
		deadline := c.cutoff
		if normal := started.Add(httpWriteTimeout); normal.Before(deadline) {
			deadline = normal
		}
		if err := http.NewResponseController(w).SetWriteDeadline(deadline); err != nil {
			http.Error(w, "Hosted response unavailable.", http.StatusServiceUnavailable)
			return
		}
		maps.Copy(w.Header(), out.header)
		w.Header().Set("Cache-Control", "no-store")
		if out.status == 0 {
			out.status = http.StatusOK
		}
		w.WriteHeader(out.status)
		_, _ = w.Write(out.body.Bytes())
	})
}

func denyExpired(w http.ResponseWriter) {
	http.Error(w, "Hosted access has expired.", http.StatusGone)
}

type hostedResponse struct {
	header   http.Header
	body     bytes.Buffer
	status   int
	overflow bool
}

func (w *hostedResponse) Header() http.Header { return w.header }

func (w *hostedResponse) WriteHeader(status int) {
	if w.status == 0 {
		w.status = status
	}
}

func (w *hostedResponse) Write(p []byte) (int, error) {
	if len(p) > maxHostedBody-w.body.Len() || w.overflow {
		w.overflow = true
		return 0, errors.New("hosted response limit exceeded")
	}
	w.WriteHeader(http.StatusOK)
	return w.body.Write(p)
}
