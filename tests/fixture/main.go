// SPDX-License-Identifier: Apache-2.0

// Loopback-only fixture for exercising a real HTTP request in an isolated container.
package main

import (
	"fmt"
	"io"
	"log"
	"net/http"
	"os"
	"time"
)

const address = "127.0.0.1:8080"

func main() {
	if os.Geteuid() != 65532 || os.Getegid() != 65532 {
		log.Fatal("unexpected service identity")
	}
	if len(os.Args) == 2 && os.Args[1] == "probe" {
		client := http.Client{Timeout: time.Second}
		resp, err := client.Get("http://" + address + "/ready")
		if err != nil {
			log.Fatal(err)
		}
		defer resp.Body.Close()
		body, err := io.ReadAll(io.LimitReader(resp.Body, 16))
		if err != nil || resp.StatusCode != 200 || string(body) != "ready\n" {
			log.Fatal("unexpected readiness response")
		}
		fmt.Println("ready")
		return
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/ready", func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprintln(w, "ready")
	})
	server := http.Server{Addr: address, Handler: mux, ReadHeaderTimeout: time.Second}
	log.Fatal(server.ListenAndServe())
}
