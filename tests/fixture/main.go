// SPDX-License-Identifier: Apache-2.0

// Loopback-only HTTP service for the disposable rollout rehearsal.
package main

import (
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"os/signal"
	"sync/atomic"
	"syscall"
	"time"
)

const address = "127.0.0.1:8080"

func main() {
	if os.Geteuid() != 65532 || os.Getegid() != 65532 {
		log.Fatal("unexpected service identity")
	}
	if len(os.Args) == 3 && os.Args[1] == "probe" {
		client := http.Client{Timeout: 2 * time.Second}
		resp, err := client.Get("http://" + address + "/ready")
		if err != nil {
			log.Fatal(err)
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(io.LimitReader(resp.Body, 32))
		want := http.StatusOK
		if os.Args[2] == "unavailable" {
			want = http.StatusServiceUnavailable
		}
		if err != nil || resp.StatusCode != want || string(body) != os.Args[2]+"\n" {
			log.Fatal("unexpected readiness response")
		}
		return
	}
	var unhealthy atomic.Bool
	fault := make(chan os.Signal, 1)
	signal.Notify(fault, syscall.SIGUSR1)
	go func() {
		<-fault
		unhealthy.Store(true)
	}()
	mux := http.NewServeMux()
	mux.HandleFunc("/ready", func(w http.ResponseWriter, r *http.Request) {
		if unhealthy.Load() {
			http.Error(w, "unavailable", http.StatusServiceUnavailable)
			return
		}
		fmt.Fprintln(w, os.Getenv("REVISION"))
	})
	server := http.Server{Addr: address, Handler: mux, ReadHeaderTimeout: time.Second}
	log.Fatal(server.ListenAndServe())
}
