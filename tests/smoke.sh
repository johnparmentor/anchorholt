#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) exit 1 ;;
esac
export GOTOOLCHAIN=local GOPROXY=off GOWORK=off CGO_ENABLED=0 GO111MODULE=off
test "$(go env GOARCH)" = "$arch"
# Use only the local default Unix socket and its built-in builder.
unset DOCKER_CONTEXT DOCKER_TLS_VERIFY DOCKER_CERT_PATH BUILDKIT_HOST
export DOCKER_HOST=unix:///var/run/docker.sock BUILDX_BUILDER=default
test -S /var/run/docker.sock
test "$(docker info --format '{{.CgroupVersion}}')" = 2
go version
docker version --format '{{.Server.Version}}'
docker buildx version
df -B1 .
work=$(mktemp -d)
trap 'rm -f "$work/service" "$work/Dockerfile"; rmdir "$work"' EXIT
test -z "$(gofmt -l tests/fixture/main.go)"
go build -trimpath -buildvcs=false -o "$work/service" tests/fixture/main.go
cp tests/fixture/Dockerfile "$work/"
python3 -ISB tests/rollout.py "$work" "$arch"
df -B1 .
