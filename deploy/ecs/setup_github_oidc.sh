#!/usr/bin/env bash
# One-time (idempotent) setup for GitHub Actions -> AWS OIDC, no static
# access keys stored in the repo. Two pieces:
#
#   1. The GitHub OIDC provider itself — account-wide, not per-repo, so this
#      is deliberately safe to re-run even if some other repo already
#      created it (checked before creating, never deleted by a teardown of
#      this app's own resources).
#   2. A deploy role trusted ONLY by this repo (`repo:${GITHUB_ORG}/${GITHUB_REPO}:*`
#      in the OIDC subject condition), scoped to exactly what ci-cd.yml needs:
#      push an image to the ordercare ECR repo, register a new task
#      definition revision, update the ECS service, and pass the two
#      existing runtime roles (ordercareEcsExecutionRole / ordercareEcsTaskRole,
#      created by create_prereqs.sh) into the new task definition. No
#      broader ECS/ECR/IAM permissions than that.
#
# Usage:
#   GITHUB_ORG=<you> GITHUB_REPO=ordercare ./deploy/ecs/setup_github_oidc.sh
#
# Prints the two GitHub repo variables ci-cd.yml needs
# (AWS_DEPLOY_ROLE_ARN, AWS_REGION) — add them under
# Settings -> Secrets and variables -> Actions -> Variables.

set -euo pipefail

REGION="ap-south-1"
ACCOUNT_ID="265402432236"
ROLE_NAME="ordercare-github-deploy-role"

: "${GITHUB_ORG:?Set GITHUB_ORG (your GitHub username or org)}"
: "${GITHUB_REPO:?Set GITHUB_REPO (e.g. ordercare)}"

OIDC_ARN="arn:aws:iam::${ACCOUNT_ID}:oidc-provider/token.actions.githubusercontent.com"

echo "== 1/2: GitHub OIDC provider (account-wide) =="
if ! aws iam get-open-id-connect-provider --open-id-connect-provider-arn "$OIDC_ARN" >/dev/null 2>&1; then
  aws iam create-open-id-connect-provider \
    --url "https://token.actions.githubusercontent.com" \
    --client-id-list "sts.amazonaws.com" \
    --thumbprint-list "6938fd4d98bab03faadb97b34396831e3780aea1" >/dev/null
  echo "Created GitHub OIDC provider"
else
  echo "GitHub OIDC provider already exists"
fi

echo "== 2/2: Deploy role scoped to repo:${GITHUB_ORG}/${GITHUB_REPO} =="

TRUST_POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": { "Federated": "${OIDC_ARN}" },
      "Action": ["sts:AssumeRoleWithWebIdentity", "sts:TagSession"],
      "Condition": {
        "StringEquals": { "token.actions.githubusercontent.com:aud": "sts.amazonaws.com" },
        "StringLike": { "token.actions.githubusercontent.com:sub": "repo:${GITHUB_ORG}/${GITHUB_REPO}:*" }
      }
    }
  ]
}
EOF
)

if ! aws iam get-role --role-name "$ROLE_NAME" >/dev/null 2>&1; then
  aws iam create-role --role-name "$ROLE_NAME" \
    --assume-role-policy-document "$TRUST_POLICY" >/dev/null
  echo "Created $ROLE_NAME"
else
  aws iam update-assume-role-policy --role-name "$ROLE_NAME" \
    --policy-document "$TRUST_POLICY" >/dev/null
  echo "$ROLE_NAME already exists, trust policy refreshed"
fi

DEPLOY_POLICY=$(cat <<EOF
{
  "Version": "2012-10-17",
  "Statement": [
    { "Effect": "Allow", "Action": "ecr:GetAuthorizationToken", "Resource": "*" },
    {
      "Effect": "Allow",
      "Action": [
        "ecr:BatchCheckLayerAvailability", "ecr:GetDownloadUrlForLayer",
        "ecr:BatchGetImage", "ecr:PutImage", "ecr:InitiateLayerUpload",
        "ecr:UploadLayerPart", "ecr:CompleteLayerUpload"
      ],
      "Resource": "arn:aws:ecr:${REGION}:${ACCOUNT_ID}:repository/ordercare"
    },
    {
      "Effect": "Allow",
      "Action": [
        "ecs:RegisterTaskDefinition", "ecs:DescribeTaskDefinition",
        "ecs:UpdateService", "ecs:DescribeServices"
      ],
      "Resource": "*"
    },
    {
      "Effect": "Allow",
      "Action": "iam:PassRole",
      "Resource": [
        "arn:aws:iam::${ACCOUNT_ID}:role/ordercareEcsExecutionRole",
        "arn:aws:iam::${ACCOUNT_ID}:role/ordercareEcsTaskRole"
      ]
    }
  ]
}
EOF
)

aws iam put-role-policy --role-name "$ROLE_NAME" \
  --policy-name ordercare-deploy-policy --policy-document "$DEPLOY_POLICY"
echo "Deploy policy attached"

echo
echo "Add these as repository VARIABLES (Settings -> Secrets and variables -> Actions -> Variables):"
echo "  AWS_DEPLOY_ROLE_ARN = arn:aws:iam::${ACCOUNT_ID}:role/${ROLE_NAME}"
echo "  AWS_REGION          = ${REGION}"
