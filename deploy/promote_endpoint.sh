#!/usr/bin/env bash
# Multi-environment promotion (Session 8), the real AWS-native mechanism, not
# a second running agent: a single Bedrock AgentCore Runtime keeps every
# deployed image as an immutable, independently-addressable VERSION
# (confirmed live: `agentcore deploy` had already produced 8 real versions
# from this pass's iteration, before this script existed). Multiple named
# ENDPOINTS on that same runtime each point at a specific version, invoked
# with `invoke-agent-runtime --qualifier <endpoint-name>`.
#
# Three endpoints, found live to need this exact shape:
#   - DEFAULT    — AWS-managed, cannot be repointed manually
#     ("UpdateAgentRuntimeEndpoint: Default endpoints are managed through
#     agent updates" — a real error hit building this). It always tracks
#     whatever was most recently deployed, closer to a `latest` tag than a
#     controlled environment.
#   - staging    — a real, independently-pinnable endpoint this script
#     controls, where the new version gets validated first.
#   - production — a second independently-pinnable endpoint, the one real
#     client traffic should actually target; only this script (after a
#     passing online eval) or rollback_endpoint.sh ever moves it.
#
# Promotion = eval/online_eval.py passes against "staging" (already pointed
# at the new version by the deploy step), then "production" gets repointed
# at that same version. No rebuild, no second container, no extra idle cost
# — this is a metadata update on an artifact that already exists.
#
# Usage:
#   ./deploy/promote_endpoint.sh <version>
set -euo pipefail

VERSION="${1:?Usage: promote_endpoint.sh <version>}"
REGION="ap-south-1"
RUNTIME_ID="ordercare-mmDFMB3qbH"

echo "== 1/3: point staging at version $VERSION =="
aws bedrock-agentcore-control update-agent-runtime-endpoint --region "$REGION" \
  --agent-runtime-id "$RUNTIME_ID" --endpoint-name staging --agent-runtime-version "$VERSION" >/dev/null
echo "staging -> v$VERSION"

echo "== 2/3: wait for staging endpoint to be READY =="
until [ "$(aws bedrock-agentcore-control get-agent-runtime-endpoint --region "$REGION" \
    --agent-runtime-id "$RUNTIME_ID" --endpoint-name staging --query status --output text)" = "READY" ]; do
  sleep 5
done

echo "== 3/3: online eval against staging =="
if python3 "$(dirname "$0")/../eval/online_eval.py" --endpoint staging; then
  echo ""
  echo "Online eval passed on staging (v$VERSION) — promoting to production."
  aws bedrock-agentcore-control update-agent-runtime-endpoint --region "$REGION" \
    --agent-runtime-id "$RUNTIME_ID" --endpoint-name production --agent-runtime-version "$VERSION" >/dev/null
  echo "production -> v$VERSION. Promotion complete."
else
  echo ""
  echo "Online eval FAILED on staging (v$VERSION) — NOT promoting. production unchanged."
  exit 1
fi
