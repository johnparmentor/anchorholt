# SPDX-License-Identifier: Apache-2.0
"""Synthetic Docker integration test. Never read real deployment inventory."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import time


def docker(*args, timeout=15):
    return subprocess.check_output(["docker", *args], text=True, timeout=timeout).strip()


def build(context, arch, revision, directory):
    metadata = directory / f"{revision}.json"
    docker("buildx", "build", "--load", "--network=none", "--provenance=false",
           "--metadata-file", metadata, "--build-arg", f"REVISION={revision}",
           "--quiet", context, timeout=60)
    result = json.loads(metadata.read_bytes())
    digest = result["containerimage.digest"]
    config = result["containerimage.config.digest"]
    for value in (digest, config):
        assert re.fullmatch(r"sha256:[0-9a-f]{64}", value)
    info = json.loads(docker("image", "inspect", config))[0]
    assert info["Architecture"] == arch and info["Id"] == config
    print(revision, arch, digest, info["Size"], "bytes", flush=True)
    return config, f"registry.example.org/demo/{revision}@{digest}"


def start(stack, image):
    cid = docker("run", "--pull=never", "-d", "--network=none", "--read-only",
                 "--cap-drop=ALL", "--security-opt=no-new-privileges",
                 "--cpus=0.25", "--memory=128m", "--pids-limit=16",
                 "--tmpfs=/tmp:rw,nosuid,nodev,noexec,size=16m", image)
    stack.callback(docker, "rm", "-f", cid)
    return cid


def probe(cid, revision):
    docker("exec", cid, "/service", "probe", revision, timeout=5)


def wait_for(cid, revision):
    for _ in range(10):
        try:
            probe(cid, revision)
            return
        except subprocess.CalledProcessError:
            time.sleep(0.25)
    raise RuntimeError(f"service never reported {revision}")


def monitor(cid, done):
    count = 0
    while not done.is_set():
        probe(cid, "api")
        count += 1
        done.wait(0.2)
    return count


def preflight(directory, host, candidate, expected):
    snapshot, proposed = directory / "host.json", directory / "candidate.json"
    snapshot.write_text(json.dumps(host))
    proposed.write_text(json.dumps(candidate))
    result = subprocess.run(
        [sys.executable, "-ESBs", "preflight.py", "check-update", snapshot, proposed,
         "--target", "demo-site", "--generation", "7"], stdout=subprocess.PIPE, timeout=5)
    report = json.loads(result.stdout)
    assert result.returncode == expected, report
    assert report["peak"]["memoryMiB"] == 384 and report["steady"]["memoryMiB"] == 256
    if expected:
        assert report["status"] == "refused" and report["shortfall"] == {"memoryMiB": 84}
    else:
        assert report["status"] == "fits" and report["nextGeneration"] == 8


def rehearse(context, arch):
    with TemporaryDirectory() as scratch, ExitStack() as stack:
        directory = Path(scratch)
        host = json.loads(Path("examples/host.json").read_bytes())
        candidate = json.loads(Path("examples/site-next.json").read_bytes())
        images = {}
        for name, manifest in zip(("site-v1", "api", "site-v2"),
                                  [w["manifest"] for w in host["current"]] + [candidate], strict=True):
            images[name], manifest["image"] = build(context, arch, name, directory)
            assert manifest["resources"] == dict(cpuMillis=250, memoryMiB=128, pids=16, scratchMiB=16)
        assert len(set(images.values())) == 3

        api = start(stack, images["api"])
        old = start(stack, images["site-v1"])
        wait_for(api, "api")
        wait_for(old, "site-v1")
        started = docker("inspect", "--format={{.State.StartedAt}}", api)
        done = Event()
        with ThreadPoolExecutor(max_workers=1) as pool:
            watcher = pool.submit(monitor, api, done)
            try:
                host["capacity"]["memoryMiB"] = 300
                preflight(directory, host, candidate, 1)
                probe(old, "site-v1")
                print("300 MiB: refused before replacement, 84 MiB short")
                host["capacity"]["memoryMiB"] = 384
                preflight(directory, host, candidate, 0)
                new = start(stack, images["site-v2"])
                wait_for(new, "site-v2")
                probe(old, "site-v1")
                docker("stop", "-t", "1", old)
                probe(new, "site-v2")
                probe(api, "api")
                print("384 MiB: overlap passed, site-v2 serving")
                docker("kill", "--signal=USR1", new)
                wait_for(new, "unavailable")
                docker("stop", "-t", "1", new)
                docker("start", old)
                wait_for(old, "site-v1")
                probe(api, "api")
                print("Observed HTTP 503 from site-v2 and restored site-v1")
            finally:
                done.set()
            samples = watcher.result()
        assert samples > 0
        assert docker("inspect", "--format={{.State.StartedAt}}", api) == started
        print(f"Native {arch} rollback passed, {samples} successful background API probes, no restart")


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Run without optimization so assertions are enabled")
    rehearse(*sys.argv[1:])
