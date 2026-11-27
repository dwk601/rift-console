//go:build unix

package main

import (
	"context"
	"errors"
	"flag"
	"fmt"
	"io"
	"io/fs"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strconv"
	"syscall"
	"time"

	"riftconsole/internal/dbconn"
)

const (
	loopback         = "127.0.0.1"
	httpWriteTimeout = 30 * time.Second
)

func listen(port int, hosted bool) (net.Listener, error) {
	host := loopback
	if hosted {
		host = "0.0.0.0"
	}
	return net.Listen("tcp4", net.JoinHostPort(host, strconv.Itoa(port)))
}

func run(ctx context.Context, port int, dist string, hosted bool, publicOrigin string) error {
	var gate *hostedConfig
	openDB := dbconn.OpenRuntime
	dbFailure := "open runtime database (check local provisioning)"
	if hosted {
		var err error
		gate, err = loadHostedConfig(publicOrigin)
		if err != nil {
			return err
		}
		openDB = dbconn.OpenHostedRuntime
		dbFailure = "open hosted runtime database"
	} else if publicOrigin != "" {
		return errors.New("-public-origin requires -hosted")
	}

	var files fs.FS
	if dist != "" {
		root, err := os.OpenRoot(dist)
		if err != nil {
			return errors.New("cannot open UI build; run make build or use -dist='' for API only")
		}
		defer root.Close()
		files = root.FS()
		index, err := fs.Stat(files, "index.html")
		if err != nil || !index.Mode().IsRegular() {
			return errors.New("UI build is missing index.html; run make build")
		}
	}

	pool, err := openDB(ctx)
	if err != nil {
		return fmt.Errorf("%s: %w", dbFailure, err)
	}
	defer pool.Close()

	listener, err := listen(port, hosted)
	if err != nil {
		return fmt.Errorf("bind HTTP listener: %w", err)
	}
	defer listener.Close()

	bound := listener.Addr().(*net.TCPAddr)
	srv := newServer(ctx, newHandler(bound, files, pool, gate), hosted)
	serveErr := make(chan error, 1)
	go func() { serveErr <- srv.Serve(listener) }()
	if hosted {
		fmt.Printf("Rift Console listening on %s behind HTTPS ingress\n", bound)
	} else {
		fmt.Printf("Rift Console listening on http://%s\n", bound)
	}

	select {
	case <-ctx.Done():
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		if err := srv.Shutdown(shutdown); err != nil {
			_ = srv.Close()
			return errors.New("HTTP shutdown timed out")
		}
	case err := <-serveErr:
		return fmt.Errorf("serve HTTP: %w", err)
	}
	return nil
}

func newServer(ctx context.Context, handler http.Handler, hosted bool) *http.Server {
	return &http.Server{
		Handler:                      handler,
		DisableGeneralOptionsHandler: hosted,
		ReadHeaderTimeout:            5 * time.Second,
		ReadTimeout:                  15 * time.Second,
		WriteTimeout:                 httpWriteTimeout,
		IdleTimeout:                  60 * time.Second,
		MaxHeaderBytes:               http.DefaultMaxHeaderBytes,
		ErrorLog:                     log.New(io.Discard, "", 0),
		BaseContext:                  func(net.Listener) context.Context { return ctx },
	}
}

func main() {
	port := flag.Int("port", 0, "HTTP port (0 selects a free port)")
	hosted := flag.Bool("hosted", false, "bind on 0.0.0.0 behind HTTPS ingress instead of 127.0.0.1")
	publicOrigin := flag.String("public-origin", "", "fixed HTTPS origin for -hosted (defaults to C9_PUBLIC_ORIGIN)")
	dist := flag.String("dist", "web/dist", "built UI directory (empty for API only)")
	flag.Parse()
	if *port < 0 || *port > 65535 || flag.NArg() != 0 {
		flag.Usage()
		os.Exit(2)
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	if err := run(ctx, *port, *dist, *hosted, *publicOrigin); err != nil {
		fmt.Fprintln(os.Stderr, err)
		os.Exit(1)
	}
}
