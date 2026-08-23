"""
A local, plain-HTTP proxy in front of AgentCore's InvokeAgentRuntime API,
built specifically because `ab` (Apache Bench, the cohort's mandated
load-test tool) cannot send SigV4-signed AWS requests — found live while
dry-running the Session 8 demo: pointing `ab` directly at an AgentCore
endpoint just times out/fails, since InvokeAgentRuntime requires IAM auth,
not a plain public HTTPS POST.

This is the standard, real-world pattern for load-testing a SigV4-authenticated
API with a tool that doesn't support SigV4: a thin local shim that does the
authenticated call on the tool's behalf. `ab` hits this proxy over plain
HTTP; the proxy signs and forwards each request via boto3 (the same
credentials this whole build has used throughout).

Usage:
    python loadtest/proxy.py &
    ab -n 50 -c 1 -t 30 -p loadtest/ticket_payload.json -T application/json \
       http://localhost:8080/invoke
"""

import json
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import boto3

REGION = os.environ.get("AWS_REGION", "ap-south-1")
AGENT_RUNTIME_ARN = "arn:aws:bedrock-agentcore:ap-south-1:265402432236:runtime/ordercare-mmDFMB3qbH"
QUALIFIER = os.environ.get("ORDERCARE_LOADTEST_ENDPOINT", "production")

_client = boto3.client("bedrock-agentcore", region_name=REGION)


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
    server = ThreadingHTTPServer(("localhost", port), ProxyHandler)
    print(f"loadtest proxy listening on http://localhost:{port}/invoke -> {QUALIFIER} endpoint")
    server.serve_forever()
