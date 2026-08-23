#!/usr/bin/env bash
# The other half of deploy/promote_endpoint.sh — rolls the "production"
# endpoint back to a previously-known-good version. Same mechanism, same reason it's
# fast and cheap: every version already exists as a real, immutable
# artifact (an already-built, already-pushed container image behind the
# scenes), so a rollback is a metadata pointer update, not a rebuild or a
# redeploy from source. This is the actual point worth landing live: the
# difference between "revert the code and redeploy" (slow, a real build)
# and "point production at what was already running an hour ago" (seconds).
#
# Usage:
#   ./deploy/rollback_endpoint.sh <known-good-version>
#   aws bedrock-agentcore-control list-agent-runtime-versions --region ap-south-1 \
#     --agent-runtime-id ordercare-mmDFMB3qbH   # to find a version number
set -euo pipefail

VERSION="${1:?Usage: rollback_endpoint.sh <known-good-version>}"
REGION="ap-south-1"
RUNTIME_ID="ordercare-mmDFMB3qbH"

CURRENT=$(aws bedrock-agentcore-control get-agent-runtime-endpoint --region "$REGION" \
  --agent-runtime-id "$RUNTIME_ID" --endpoint-name production --query liveVersion --output text)

echo "production is currently on v$CURRENT. Rolling back to v$VERSION."
aws bedrock-agentcore-control update-agent-runtime-endpoint --region "$REGION" \
  --agent-runtime-id "$RUNTIME_ID" --endpoint-name production --agent-runtime-version "$VERSION" >/dev/null
echo "production -> v$VERSION. Rollback complete — no rebuild, no redeploy."

echo ""
echo "Confirming with a live online eval against production:"
python3 "$(dirname "$0")/../eval/online_eval.py" --endpoint production
