#!/usr/bin/env bash
# SPDX-License-Identifier: Apache-2.0
set -euo pipefail

case "$(uname -m)" in
  x86_64) arch=amd64 ;;
  aarch64) arch=arm64 ;;
  *) exit 1 ;;
esac
test "$(go env GOARCH)" = "$arch"
go version
docker version --format '{{.Server.Version}}'
df -B1 .
cid=
work=$(mktemp -d)
trap 'if [[ -n ${cid:-} ]]; then docker rm -f "$cid" >/dev/null; fi; rm -f "$work/service" "$work/Dockerfile"; rmdir "$work"' EXIT
export GOTOOLCHAIN=local GOPROXY=off GOWORK=off CGO_ENABLED=0 GO111MODULE=off
test -z "$(gofmt -l tests/fixture/main.go)"
go build -trimpath -buildvcs=false -o "$work/service" tests/fixture/main.go
cp tests/fixture/Dockerfile "$work/"
image=$(docker build --network=none --quiet "$work")
test "$(docker image inspect --format '{{.Architecture}}' "$image")" = "$arch"
docker image inspect --format 'Image {{.Id}} {{.Architecture}} {{.Size}} bytes' "$image"
df -B1 .
cid=$(docker run -d --network none --read-only --cap-drop ALL \
  --security-opt no-new-privileges --memory 128m --cpus 0.5 --pids-limit 32 "$image")
for attempt in {1..10}; do
  if docker exec "$cid" /service probe; then
    echo "Native $arch HTTP smoke passed"
    exit 0
  fi
  sleep 1
done
exit 1
