// SPDX-License-Identifier: Apache-2.0

// Unix socket HTTP service for the disposable rollout rehearsal.
package main

import (
	"fmt"
	"log"
	"net"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"sync/atomic"
	"syscall"
	"time"
)

func checkLimits() {
	for key, expected := range map[string]string{
		"cpu.max":    "25000 100000",
		"memory.max": "134217728",
		"pids.max":   "16",
	} {
		value, err := os.ReadFile("/sys/fs/cgroup/" + key)
		if err != nil || strings.TrimSpace(string(value)) != expected {
			log.Fatalf("unexpected cgroup limit %s: %s (%v)", key, value, err)
		}
	}
	var fs syscall.Statfs_t
	if syscall.Statfs("/tmp", &fs) != nil || fs.Blocks*uint64(fs.Bsize) != 16<<20 {
		log.Fatal("unexpected scratch size")
	}
}

func main() {
	if os.Geteuid() != 65532 || os.Getegid() != 65532 {
		log.Fatal("unexpected service identity")
	}
	checkLimits()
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
	server := http.Server{Handler: mux, ReadHeaderTimeout: time.Second}
	socket, err := net.Listen("unix", "/endpoint/http.sock")
	if err != nil {
		log.Fatal(err)
	}
	// The outer directory is private to the rehearsal. Only this socket is shared.
	if err := os.Chmod("/endpoint/http.sock", 0666); err != nil {
		log.Fatal(err)
	}
	log.Fatal(server.Serve(socket))
}
