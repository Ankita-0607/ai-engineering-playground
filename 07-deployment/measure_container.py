"""Build the image and measure what a deploy cares about: build time, size, cold start, first requests.

    python 07-deployment/measure_container.py --base mirror.gcr.io/library/python:3.12-slim

Cold start = `docker run` until /readyz returns 200 (process start, imports, docs
indexed). Measured `--starts` times. Then a few questions go through the container.

--proxy-ca passes a TLS-intercepting proxy's CA bundle to the build (as a BuildKit
secret) and to the container (read-only mount); only needed in sandboxes like the
one these numbers were measured in. The API key is passed by name (-e VAR), so its
value never appears in a command line.
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import subprocess
import sys
import time
from pathlib import Path

import httpx

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
IMAGE = "docsqa:p7"
QUESTIONS = ["How much does the Pro plan cost per month?", "Can Nimbus jobs run on GPUs?",
             "How long do CLI tokens last?", "What is the largest webhook payload Nimbus accepts?"]  # fmt: skip


def sh(*args: str, **kw) -> str:
    res = subprocess.run(list(args), capture_output=True, text=True, **kw)
    if res.returncode != 0:
        raise RuntimeError(f"{' '.join(args[:3])} failed:\n{res.stderr[-2000:]}")
    return res.stdout.strip()


def build(base: str | None, proxy_ca: str | None) -> float:
    cmd = ["docker", "build", "-q", "-f", "07-deployment/Dockerfile", "-t", IMAGE, "--no-cache"]
    if base:
        cmd += ["--build-arg", f"BASE={base}"]
    if proxy_ca:
        cmd += ["--network", "host", "--secret", f"id=ca,src={proxy_ca}"]
        for var in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"):
            if os.environ.get(var):
                cmd += ["--build-arg", f"{var}={os.environ[var]}"]
    cmd.append(".")  # build context: the repo root
    for attempt in (1, 2):  # package downloads occasionally fail; one retry, and the timing is the successful build
        start = time.perf_counter()
        try:
            sh(*cmd, cwd=ROOT)
            return time.perf_counter() - start
        except RuntimeError as exc:
            if attempt == 2:
                raise
            print(f"build failed, retrying once:\n{exc}", file=sys.stderr)
    raise AssertionError("unreachable")


def run_args(port: int, proxy_ca: str | None) -> list[str]:
    key_var = "ANTHROPIC_API_KEY" if os.environ.get("ANTHROPIC_API_KEY") else "PLAYGROUND_ANTHROPIC_API_KEY"
    args = ["docker", "run", "-d", "--rm", "-e", key_var, "-e", f"PORT={port}"]
    if proxy_ca:
        args += ["--network", "host", "-v", f"{proxy_ca}:/etc/proxy-ca.crt:ro", "-e", "SSL_CERT_FILE=/etc/proxy-ca.crt"]
        for var in ("HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY"):
            if os.environ.get(var):
                args += ["-e", var]
    else:
        args += ["-p", f"{port}:{port}"]
    return args + [IMAGE]


def cold_start(port: int, proxy_ca: str | None) -> tuple[str, float]:
    start = time.perf_counter()
    cid = sh(*run_args(port, proxy_ca))
    while time.perf_counter() - start < 60:
        try:
            if httpx.get(f"http://127.0.0.1:{port}/readyz", timeout=0.5).status_code == 200:
                return cid, time.perf_counter() - start
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    logs = sh("docker", "logs", cid)
    sh("docker", "stop", cid)
    raise RuntimeError(f"container never became ready:\n{logs}")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default=None)
    ap.add_argument("--proxy-ca", default=None)
    ap.add_argument("--starts", type=int, default=5)
    ap.add_argument("--port", type=int, default=8090)
    ap.add_argument("--out", default=str(HERE / "results" / "container.json"))
    args = ap.parse_args()

    build_s = build(args.base, args.proxy_ca)
    size_mb = int(sh("docker", "image", "inspect", IMAGE, "--format", "{{.Size}}")) / 1e6
    starts, requests = [], []
    for i in range(args.starts):
        cid, ready_s = cold_start(args.port, args.proxy_ca)
        starts.append(round(ready_s, 3))
        try:
            if i == 0:  # first requests after a cold start: model call through the container
                for q in QUESTIONS:
                    t = time.perf_counter()
                    r = httpx.post(f"http://127.0.0.1:{args.port}/v1/ask", json={"question": q}, timeout=60)
                    requests.append({"question": q, "status": r.status_code, "latency_s": round(time.perf_counter() - t, 3),
                                     "answerable": r.json().get("answerable"), "answer": r.json().get("answer")})  # fmt: skip
                mem = sh("docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", cid)
        finally:
            sh("docker", "stop", "-t", "2", cid)
    report = {
        "image": IMAGE,
        "base": args.base or "python:3.12-slim",
        "build_s_no_cache": round(build_s, 1),
        "image_size_mb": round(size_mb, 1),
        "cold_start_s": starts,
        "cold_start_p50_s": round(statistics.median(starts), 3),
        "memory_after_requests": mem,
        "first_requests": requests,
    }
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2))
    print(json.dumps({k: v for k, v in report.items() if k != "first_requests"}, indent=2))
    for r in requests:
        print(r["status"], r["latency_s"], r["answerable"], (r["answer"] or "")[:70])


if __name__ == "__main__":
    sys.exit(main())
