#!/usr/bin/env bash
# Creates every ECS prerequisite for the raw-SDK agent, in dependency
# order: ECR image tag, security groups, IAM roles, log group, secrets,
# target group, ALB, task definition, cluster, service.
#
# Idempotent-ish: each step checks whether its resource already exists
# before creating it, so re-running after a partial failure skips what's
# already there instead of erroring out.
#
# Requires ANTHROPIC_API_KEY and GROQ_API_KEY set in your shell before
# running (llm_provider.FallbackProvider tries Groq first, Anthropic
# last, so both keys are needed at container start, not just one). Never
# embeds either in this file. RDS_DATABASE_URL is optional — if unset, the
# secret is created with a placeholder value; update it for real once
# Part E (RDS) is provisioned and seeded:
#   aws secretsmanager put-secret-value --region ap-south-1 \
#     --secret-id ordercare/rds-database-url --secret-string "$RDS_DATABASE_URL"
#
# Usage:
#   ANTHROPIC_API_KEY=sk-ant-... GROQ_API_KEY=gsk_... ./create_prereqs.sh
set -euo pipefail

REGION="ap-south-1"
ACCOUNT_ID="265402432236"
VPC_ID="vpc-0348868ea501856ca"
SUBNET_IDS=("subnet-0b727115aa38fec93" "subnet-0ff4784dc4962633d" "subnet-0d7a08ec92d969a04")

CLUSTER="ordercare"
SERVICE="ordercare-svc"
ALB_NAME="ordercare-alb"
TG_NAME="ordercare-tg"
ALB_SG_NAME="ordercare-alb-sg"
ECS_SG_NAME="ordercare-ecs-sg"
LOG_GROUP="/ecs/ordercare"
EXEC_ROLE_NAME="ordercareEcsExecutionRole"
TASK_ROLE_NAME="ordercareEcsTaskRole"
TASK_FAMILY="ordercare"

: "${ANTHROPIC_API_KEY:?Set ANTHROPIC_API_KEY in your shell before running this script}"
: "${GROQ_API_KEY:?Set GROQ_API_KEY in your shell before running this script (llm_provider.FallbackProvider tries Groq first)}"
RDS_DATABASE_URL="${RDS_DATABASE_URL:-postgresql://PLACEHOLDER:PLACEHOLDER@PLACEHOLDER:5432/ordercare}"

echo "== 1/10: ECR image tag =="
# The image currently sitting in ECR was pushed earlier tagged "session-6"
# (from before the naming convention changed to plain "ordercare"). Alias
# it under "latest" via ECR's own API, no rebuild or repush needed —
# task-definition.json now references ordercare:latest.
if ! aws ecr describe-images --region "$REGION" --repository-name ordercare \
    --image-ids imageTag=latest >/dev/null 2>&1; then
  MANIFEST=$(aws ecr batch-get-image --region "$REGION" --repository-name ordercare \
    --image-ids imageTag=session-6 --query 'images[0].imageManifest' --output text)
  MEDIA_TYPE=$(aws ecr batch-get-image --region "$REGION" --repository-name ordercare \
    --image-ids imageTag=session-6 --query 'images[0].imageManifestMediaType' --output text)
  aws ecr put-image --region "$REGION" --repository-name ordercare \
    --image-tag latest --image-manifest "$MANIFEST" --image-manifest-media-type "$MEDIA_TYPE" >/dev/null
  echo "Tagged existing session-6 image as latest"
else
  echo "ordercare:latest already exists in ECR"
fi

echo "== 2/10: Security groups =="

ALB_SG_ID=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters "Name=group-name,Values=$ALB_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || echo "None")
if [ "$ALB_SG_ID" == "None" ] || [ -z "$ALB_SG_ID" ]; then
  ALB_SG_ID=$(aws ec2 create-security-group --region "$REGION" \
    --group-name "$ALB_SG_NAME" --description "ALB SG for ordercare" --vpc-id "$VPC_ID" \
    --query 'GroupId' --output text)
  aws ec2 authorize-security-group-ingress --region "$REGION" \
    --group-id "$ALB_SG_ID" --protocol tcp --port 80 --cidr 0.0.0.0/0 >/dev/null
  echo "Created ALB security group: $ALB_SG_ID"
else
  echo "ALB security group already exists: $ALB_SG_ID"
fi

ECS_SG_ID=$(aws ec2 describe-security-groups --region "$REGION" \
  --filters "Name=group-name,Values=$ECS_SG_NAME" "Name=vpc-id,Values=$VPC_ID" \
  --query 'SecurityGroups[0].GroupId' --output text 2>/dev/null || echo "None")
if [ "$ECS_SG_ID" == "None" ] || [ -z "$ECS_SG_ID" ]; then
  ECS_SG_ID=$(aws ec2 create-security-group --region "$REGION" \
    --group-name "$ECS_SG_NAME" --description "ECS task SG for ordercare" --vpc-id "$VPC_ID" \
    --query 'GroupId' --output text)
  aws ec2 authorize-security-group-ingress --region "$REGION" \
    --group-id "$ECS_SG_ID" --protocol tcp --port 8000 --source-group "$ALB_SG_ID" >/dev/null
  echo "Created ECS security group: $ECS_SG_ID"
else
  echo "ECS security group already exists: $ECS_SG_ID"
fi

echo "== 3/10: IAM roles =="

TRUST_POLICY='{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}'

if ! aws iam get-role --role-name "$EXEC_ROLE_NAME" >/dev/null 2>&1; then
  aws iam create-role --role-name "$EXEC_ROLE_NAME" \
    --assume-role-policy-document "$TRUST_POLICY" >/dev/null
  aws iam attach-role-policy --role-name "$EXEC_ROLE_NAME" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
  # Execution role needs to read the three secrets referenced in
  # task-definition.json to inject them as env vars at container start.
  SECRETS_POLICY=$(cat <<EOF
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Action":"secretsmanager:GetSecretValue","Resource":["arn:aws:secretsmanager:${REGION}:${ACCOUNT_ID}:secret:ordercare/anthropic-api-key-*","arn:aws:secretsmanager:${REGION}:${ACCOUNT_ID}:secret:ordercare/groq-api-key-*","arn:aws:secretsmanager:${REGION}:${ACCOUNT_ID}:secret:ordercare/rds-database-url-*"]}]}
EOF
)
  aws iam put-role-policy --role-name "$EXEC_ROLE_NAME" \
    --policy-name ordercareSecretsRead --policy-document "$SECRETS_POLICY"
  echo "Created $EXEC_ROLE_NAME"
else
  echo "$EXEC_ROLE_NAME already exists"
fi

if ! aws iam get-role --role-name "$TASK_ROLE_NAME" >/dev/null 2>&1; then
  aws iam create-role --role-name "$TASK_ROLE_NAME" \
    --assume-role-policy-document "$TRUST_POLICY" >/dev/null
  echo "Created $TASK_ROLE_NAME"
else
  echo "$TASK_ROLE_NAME already exists"
fi

# Not "no permissions attached, deliberately minimal" anymore — that was true
# when AnthropicProvider/GroqProvider called their APIs directly over HTTPS
# with no AWS credentials involved. rds_retriever.py now calls Amazon Bedrock
# Titan Text Embeddings V2 via boto3 at request time (see
# S6/session-6-live-demo.md's Known issues: the ECS task hit a live
# AccessDeniedException on bedrock:InvokeModel before this was added), so the
# task role needs this one permission, scoped to just the embedding model,
# not a broader Bedrock wildcard.
aws iam put-role-policy --role-name "$TASK_ROLE_NAME" \
  --policy-name BedrockEmbeddingInvocation \
  --policy-document '{
    "Version": "2012-10-17",
    "Statement": [
      {
        "Sid": "BedrockEmbeddingInvocation",
        "Effect": "Allow",
        "Action": "bedrock:InvokeModel",
        "Resource": "arn:aws:bedrock:*::foundation-model/amazon.titan-embed-text-v2:0"
      }
    ]
  }' >/dev/null
echo "Ensured BedrockEmbeddingInvocation policy on $TASK_ROLE_NAME"

echo "== 4/10: CloudWatch log group =="
if ! aws logs describe-log-groups --region "$REGION" --log-group-name-prefix "$LOG_GROUP" \
    --query "logGroups[?logGroupName=='$LOG_GROUP']" --output text | grep -q .; then
  aws logs create-log-group --region "$REGION" --log-group-name "$LOG_GROUP"
  echo "Created log group $LOG_GROUP"
else
  echo "Log group $LOG_GROUP already exists"
fi

echo "== 5/10: Secrets Manager =="
if ! aws secretsmanager describe-secret --region "$REGION" --secret-id ordercare/anthropic-api-key >/dev/null 2>&1; then
  aws secretsmanager create-secret --region "$REGION" \
    --name ordercare/anthropic-api-key --secret-string "$ANTHROPIC_API_KEY" >/dev/null
  echo "Created secret ordercare/anthropic-api-key"
else
  echo "Secret ordercare/anthropic-api-key already exists (not overwritten)"
fi

if ! aws secretsmanager describe-secret --region "$REGION" --secret-id ordercare/groq-api-key >/dev/null 2>&1; then
  aws secretsmanager create-secret --region "$REGION" \
    --name ordercare/groq-api-key --secret-string "$GROQ_API_KEY" >/dev/null
  echo "Created secret ordercare/groq-api-key"
else
  echo "Secret ordercare/groq-api-key already exists (not overwritten)"
fi

if ! aws secretsmanager describe-secret --region "$REGION" --secret-id ordercare/rds-database-url >/dev/null 2>&1; then
  aws secretsmanager create-secret --region "$REGION" \
    --name ordercare/rds-database-url --secret-string "$RDS_DATABASE_URL" >/dev/null
  echo "Created secret ordercare/rds-database-url (placeholder until Part E's RDS is real, see this script's header)"
else
  echo "Secret ordercare/rds-database-url already exists (not overwritten)"
fi

echo "== 6/10: Target group =="
TG_ARN=$(aws elbv2 describe-target-groups --region "$REGION" --names "$TG_NAME" \
  --query 'TargetGroups[0].TargetGroupArn' --output text 2>/dev/null || echo "None")
if [ "$TG_ARN" == "None" ] || [ -z "$TG_ARN" ]; then
  TG_ARN=$(aws elbv2 create-target-group --region "$REGION" \
    --name "$TG_NAME" --protocol HTTP --port 8000 --vpc-id "$VPC_ID" --target-type ip \
    --health-check-path /health --health-check-interval-seconds 30 \
    --health-check-timeout-seconds 5 --healthy-threshold-count 2 --unhealthy-threshold-count 3 \
    --query 'TargetGroups[0].TargetGroupArn' --output text)
  echo "Created target group: $TG_ARN"
else
  echo "Target group already exists: $TG_ARN"
fi

echo "== 7/10: ALB (billing starts here) =="
ALB_ARN=$(aws elbv2 describe-load-balancers --region "$REGION" --names "$ALB_NAME" \
  --query 'LoadBalancers[0].LoadBalancerArn' --output text 2>/dev/null || echo "None")
if [ "$ALB_ARN" == "None" ] || [ -z "$ALB_ARN" ]; then
  ALB_ARN=$(aws elbv2 create-load-balancer --region "$REGION" \
    --name "$ALB_NAME" --subnets "${SUBNET_IDS[@]}" --security-groups "$ALB_SG_ID" \
    --scheme internet-facing --type application \
    --query 'LoadBalancers[0].LoadBalancerArn' --output text)
  aws elbv2 create-listener --region "$REGION" \
    --load-balancer-arn "$ALB_ARN" --protocol HTTP --port 80 \
    --default-actions "Type=forward,TargetGroupArn=$TG_ARN" >/dev/null
  echo "Created ALB: $ALB_ARN"
else
  echo "ALB already exists: $ALB_ARN"
fi

echo "== 8/10: Register task definition =="
TASK_DEF_JSON=$(cat "$(dirname "$0")/task-definition.json" \
  | sed "s/<ACCOUNT_ID>/${ACCOUNT_ID}/g; s/<REGION>/${REGION}/g")
echo "$TASK_DEF_JSON" > /tmp/ordercare-task-def.json
aws ecs register-task-definition --region "$REGION" \
  --cli-input-json "file:///tmp/ordercare-task-def.json" >/dev/null
echo "Registered task definition family: $TASK_FAMILY"

echo "== 9/10: ECS cluster =="
CLUSTER_STATUS=$(aws ecs describe-clusters --region "$REGION" --clusters "$CLUSTER" \
  --query 'clusters[0].status' --output text 2>/dev/null || echo "MISSING")
if [ "$CLUSTER_STATUS" != "ACTIVE" ]; then
  aws ecs create-cluster --region "$REGION" --cluster-name "$CLUSTER" >/dev/null
  echo "Created ECS cluster: $CLUSTER"
else
  echo "ECS cluster already active: $CLUSTER"
fi

echo "== 10/10: ECS service (billing starts here) =="
SVC_STATUS=$(aws ecs describe-services --region "$REGION" --cluster "$CLUSTER" --services "$SERVICE" \
  --query 'services[0].status' --output text 2>/dev/null || echo "MISSING")
if [ "$SVC_STATUS" != "ACTIVE" ]; then
  SUBNETS_CSV=$(IFS=,; echo "${SUBNET_IDS[*]}")
  aws ecs create-service --region "$REGION" \
    --cluster "$CLUSTER" --service-name "$SERVICE" \
    --task-definition "$TASK_FAMILY" --desired-count 1 --launch-type FARGATE \
    --network-configuration "awsvpcConfiguration={subnets=[${SUBNETS_CSV}],securityGroups=[${ECS_SG_ID}],assignPublicIp=ENABLED}" \
    --load-balancers "targetGroupArn=${TG_ARN},containerName=ordercare,containerPort=8000" >/dev/null
  echo "Created ECS service: $SERVICE"
else
  echo "ECS service already active: $SERVICE"
fi

echo
echo "Done. Fetch the ALB DNS with:"
echo "  aws elbv2 describe-load-balancers --region $REGION --names $ALB_NAME --query 'LoadBalancers[0].DNSName' --output text"
echo
echo "Give the service 1-2 minutes to pass health checks, then:"
echo "  curl -sf \"http://\$(aws elbv2 describe-load-balancers --region $REGION --names $ALB_NAME --query 'LoadBalancers[0].DNSName' --output text)/health\" | python3 -m json.tool"
