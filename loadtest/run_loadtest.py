"""
Async load-test client for proxy.py, replacing `ab` for this workload.

Why not ab: ab's "Failed requests" bucket only covers connect/receive/
length/exception errors on ab's own client side, with no response body
and no exception surfaced - a real bug looks identical to a load/timeout
issue from ab's output alone. Found live: an `ab -n 50 -c 1 -t 30`
run against this proxy showed near-total failure, and `-l` (disabling
ab's response-length check) didn't help, because the failures weren't a
length mismatch - they were the proxy immediately 502ing on a config bug
(wrong AgentCore endpoint qualifier), invisible from ab's pass/fail count
alone. See proxy.py's own docstring for the specific bugs this caught.

This script talks to the same proxy over plain HTTP with real async
concurrency and reports the actual outcome of every request: status
code, exception type, and latency - so a genuine Bedrock throttle/
timeout looks different from a proxy connection-pool queue, which looks
different from a config bug throwing before any real work happens.

Usage:
    python loadtest/proxy.py &
    python loadtest/run_loadtest.py -n 50 -c 10 --payload loadtest/ticket_payload.json
    python loadtest/run_loadtest.py -n 200 -c 20 --timeout 90 --payload loadtest/ticket_payload.json
"""

import argparse
import asyncio
import json
import time
from collections import Counter
from dataclasses import dataclass

import httpx

DEFAULT_PAYLOAD = {"customer_id": "cust_1001", "message": "What is the status of order ord_5001?"}


@dataclass
class Result:
    ok: bool
    status: int | None
    error: str | None
    latency: float


async def one_request(client: httpx.AsyncClient, url: str, payload: bytes, sem: asyncio.Semaphore) -> Result:
    async with sem:
        start = time.perf_counter()
        try:
            resp = await client.post(url, content=payload, headers={"Content-Type": "application/json"})
            latency = time.perf_counter() - start
            return Result(ok=resp.status_code < 400, status=resp.status_code, error=None, latency=latency)
        except httpx.TimeoutException as e:
            return Result(ok=False, status=None, error=f"timeout: {e}", latency=time.perf_counter() - start)
        except httpx.HTTPError as e:
            return Result(ok=False, status=None, error=f"{type(e).__name__}: {e}", latency=time.perf_counter() - start)


async def run(url: str, n: int, concurrency: int, timeout: float, payload: bytes) -> list[Result]:
    sem = asyncio.Semaphore(concurrency)
    limits = httpx.Limits(max_connections=concurrency, max_keepalive_connections=concurrency)
    async with httpx.AsyncClient(timeout=timeout, limits=limits) as client:
        tasks = [one_request(client, url, payload, sem) for _ in range(n)]
        return await asyncio.gather(*tasks)


def percentile(sorted_vals: list[float], pct: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = min(len(sorted_vals) - 1, int(len(sorted_vals) * pct))
    return sorted_vals[idx]


def report(results: list[Result], wall_time: float) -> None:
    n = len(results)
    oks = [r for r in results if r.ok]
    fails = [r for r in results if not r.ok]
    latencies = sorted(r.latency for r in results)
    status_counts = Counter(r.status for r in results if r.status is not None)
    error_counts = Counter(r.error for r in fails if r.error is not None)

    print(f"\n{'=' * 60}")
    print(f"Requests:      {n}")
    print(f"Wall time:     {wall_time:.2f}s  ({n / wall_time:.2f} req/s)")
    print(f"Succeeded:     {len(oks)}")
    print(f"Failed:        {len(fails)}")
    print(f"\nStatus codes:")
    for status, count in sorted(status_counts.items()):
        print(f"  {status}: {count}")
    if error_counts:
        print(f"\nClient-side errors (no HTTP response received):")
        for err, count in error_counts.most_common():
            print(f"  {count}x  {err}")
    if latencies:
        print(f"\nLatency (all requests, including failures):")
        print(f"  min:  {latencies[0]:.2f}s")
        print(f"  p50:  {percentile(latencies, 0.50):.2f}s")
        print(f"  p90:  {percentile(latencies, 0.90):.2f}s")
        print(f"  p99:  {percentile(latencies, 0.99):.2f}s")
        print(f"  max:  {latencies[-1]:.2f}s")
    print(f"{'=' * 60}\n")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("-n", "--requests", type=int, default=50, help="total number of requests")
    parser.add_argument("-c", "--concurrency", type=int, default=10, help="max concurrent in-flight requests")
    parser.add_argument("--url", default="http://localhost:8080/invoke", help="proxy URL")
    parser.add_argument("--timeout", type=float, default=90.0, help="per-request client timeout, seconds")
    parser.add_argument("--payload", default=None, help="path to a JSON payload file (default: built-in sample)")
    args = parser.parse_args()

    if args.payload:
        with open(args.payload, "rb") as f:
            payload = f.read()
    else:
        payload = json.dumps(DEFAULT_PAYLOAD).encode()

    print(f"POST {args.url}  n={args.requests} c={args.concurrency} timeout={args.timeout}s")
    start = time.perf_counter()
    results = asyncio.run(run(args.url, args.requests, args.concurrency, args.timeout, payload))
    wall_time = time.perf_counter() - start
    report(results, wall_time)


if __name__ == "__main__":
    main()
