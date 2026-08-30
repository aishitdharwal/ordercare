"""
A local, plain-HTTP proxy in front of AgentCore's InvokeAgentRuntime API,
built because InvokeAgentRuntime requires SigV4-signed IAM auth, which
neither `ab` nor a plain HTTP load-test client can send. This is the
standard pattern for load-testing a SigV4-authenticated API with a tool
that doesn't support SigV4: a thin local shim does the authenticated call
via boto3 (this build's own credentials); the load-test client just talks
plain HTTP to localhost.

`ab` was the original plan here (see git history) and was dropped after a
live debugging pass on the loadtest-demo sibling project: `ab` only
reports a pass/fail count, with no response body and no exception
surfaced, so a real bug here is indistinguishable from a load/timeout
issue from `ab`'s output alone. `run_loadtest.py` (this directory)
replaces it with an async client that reports actual status codes and
error bodies per request — see `loadtest/README.md`.

That same debugging pass caught two config bugs worth flagging for
whoever runs this against a real deployment:
  1. AgentCore's default deployed endpoint is named "DEFAULT", not
     "production" — confirm with `agentcore status --agent <name>`
     before assuming the qualifier below is right for your deploy.
  2. Some Bedrock models (e.g. amazon.nova-pro-v1:0 in ap-south-1) aren't
     invokable via a raw on-demand model ID and need a cross-region
     inference profile ID instead (e.g. apac.amazon.nova-pro-v1:0) — not
     directly relevant to this proxy, but the same "confirm it's not
     silently wrong" instinct applies to anything hardcoded below.

Usage:
    python loadtest/proxy.py &
    python loadtest/run_loadtest.py -n 50 -c 10 --payload loadtest/ticket_payload.json
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import boto3
from botocore.config import Config

REGION = os.environ.get("AWS_REGION", "ap-south-1")
AGENT_RUNTIME_ARN = "arn:aws:bedrock-agentcore:ap-south-1:265402432236:runtime/ordercare-mmDFMB3qbH"
QUALIFIER = os.environ.get("ORDERCARE_LOADTEST_ENDPOINT", "DEFAULT")

# max_pool_connections defaults to 10 - raise it past any -c you plan to
# test, or requests above that queue for a pool slot and can time out
# client-side before boto3 even sends them. Also set explicit timeouts so
# a stuck call fails fast and visibly (as a proxy-side 502) instead of
# hanging until the load-test client gives up first.
_client = boto3.client(
    "bedrock-agentcore",
    region_name=REGION,
    config=Config(max_pool_connections=100, connect_timeout=10, read_timeout=90, retries={"max_attempts": 0}),
)


class ProxyHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass  # ab already reports pass/fail counts; per-request stdout logging just slows this down under load

    def do_POST(self):
        if self.path != "/invoke":
            self.send_response(404)
            self.end_headers()
            return

        length = int(self.headers.get("Content-Length", 0))
        payload = self.rfile.read(length)

        try:
            resp = _client.invoke_agent_runtime(
                agentRuntimeArn=AGENT_RUNTIME_ARN,
                qualifier=QUALIFIER,
                payload=payload,
            )
            body = resp["response"].read()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(body)
        except Exception as e:
            self.send_response(502)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(json.dumps({"error": str(e)}).encode())


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 8080))
    # socketserver's default listen backlog is 5 - too small for load-test
    # concurrency; a burst of connections beyond this gets refused by the
    # OS before the handler (or boto3) ever sees them.
    ThreadingHTTPServer.request_queue_size = 128
    server = ThreadingHTTPServer(("localhost", port), ProxyHandler)
    print(f"loadtest proxy listening on http://localhost:{port}/invoke -> {QUALIFIER} endpoint")
    server.serve_forever()
