# Load Testing ordercare

## Why not `ab` directly

`ab` (Apache Bench) can't send SigV4-signed AWS requests, and AgentCore's
`InvokeAgentRuntime` API requires IAM auth — a plain HTTPS POST from `ab`
just times out. `proxy.py` exists to bridge that: it accepts plain HTTP
locally and makes the real signed call to Bedrock via `boto3` on the
caller's behalf.

## Why `ab` itself was dropped in favor of `run_loadtest.py`

Even with the proxy in place, `ab` gives you a pass/fail count and a
"Non-2xx responses" bucket — no response body, no exception. During a
dry run, `ab -n 50 -c 1 -t 30 ... http://localhost:8080/invoke` showed
near-total failure, and `-l` (disabling ab's response-length sanity
check) didn't change anything. That's the tell: the failures weren't a
length mismatch at all. Without the response body, though, `ab`'s
output gave no way to tell that apart from real throttling, a timeout,
or a proxy-side bottleneck — every one of those hypotheses looked
identical from a bare failure count.

Switching to a client that surfaces the actual per-request status code
and error body turned a multi-hour guessing exercise into a single
`curl` call: the proxy was throwing `ResourceNotFoundException` because
its qualifier default (`"production"`) didn't match the AgentCore
endpoint's real name (`"DEFAULT"`). `run_loadtest.py` is that client,
kept for this project going forward instead of `ab`.

## Usage

```bash
# 1. Start the proxy (from the repo root)
python loadtest/proxy.py &

# 2. Confirm the deployed endpoint's actual qualifier before trusting the
#    proxy's default — AgentCore's default endpoint is usually "DEFAULT",
#    not "production":
agentcore status --agent <your-agent-name>

# If it differs from the proxy's default, override it:
ORDERCARE_LOADTEST_ENDPOINT=<actual-qualifier> python loadtest/proxy.py &

# 3. Sanity-check one request before load-testing:
curl -s -X POST http://localhost:8080/invoke \
  -H "Content-Type: application/json" \
  -d @loadtest/ticket_payload.json

# 4. Run the load test
python loadtest/run_loadtest.py -n 50 -c 10 --payload loadtest/ticket_payload.json

# Push concurrency to find real limits (Bedrock throttling, proxy pool, etc.)
python loadtest/run_loadtest.py -n 200 -c 25 --payload loadtest/ticket_payload.json
```

## Reading the output

`run_loadtest.py` reports, per run: total requests, wall time, req/s,
a breakdown of actual HTTP status codes, any client-side errors (timeouts,
connection failures — distinct from a real HTTP error response), and
latency percentiles (p50/p90/p99/max). A 502 with a body worth reading:

```bash
curl -s -X POST http://localhost:8080/invoke \
  -H "Content-Type: application/json" \
  -d @loadtest/ticket_payload.json
```

If requests are failing, read the body before assuming it's load-related
— it's a real error message from `boto3`/AgentCore, not a generic
failure. If the agent itself errors (a 502 whose body is a
`RuntimeClientError`, not a config-level `ResourceNotFoundException`),
check the deployed agent's own CloudWatch logs:

```bash
aws logs tail /aws/bedrock-agentcore/runtimes/<runtime-id>-DEFAULT --since 15m --follow
```

## Known config traps (both caught live during this project)

1. **Endpoint qualifier mismatch.** `proxy.py`'s `QUALIFIER` must match
   the real deployed endpoint's name, not a guessed default. Check with
   `agentcore status`.
2. **Model ID vs. inference profile.** Some Bedrock models aren't
   invokable via a raw on-demand model ID in every region and need a
   cross-region inference profile ID instead (e.g. `apac.amazon.nova-pro-v1:0`
   rather than `amazon.nova-pro-v1:0` in `ap-south-1`). Not this proxy's
   concern directly, but the same class of silent config bug — verify
   with `aws bedrock list-inference-profiles --region <region>` if the
   agent itself 500s after the proxy successfully reaches it.
