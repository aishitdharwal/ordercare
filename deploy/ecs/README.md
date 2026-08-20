# Session 6 — ECS Deploy Path

Manual steps, done by hand against the real AWS console/CLI — not automated by Claude,
per the "don't deploy anything, just build" instruction this pass. Cross-reference
`S6/aws-prep-runbook.md` for the full pre-session checklist this summarizes.

## What's already built (this repo)

- `deploy/Dockerfile` — containerizes `deploy/app.py`'s FastAPI wrapper around the real
  `harnessed_agent.TicketSession`.
- `deploy/ecs/task-definition.json` — Fargate task definition. Every `<ACCOUNT_ID>`,
  `<REGION>` placeholder needs a real value substituted before registering it — this
  file is a template, not something to `register-task-definition` as-is.

## Steps, in order

0. **RDS (do this before anything else below):** provision the shared RDS
   PostgreSQL instance and run `deploy/rds_seed.py` against it once — see
   `S6/aws-prep-runbook.md` §3. Skipping this doesn't make the deploy fail; it makes
   every retrieval silently return "no doc scored above threshold" (an empty
   `policy_docs` table looks identical to an honest gap), which is a worse failure
   mode than a crash because nothing on screen says seeding was skipped.
1. **ECR:** create a repository (`aws ecr create-repository --repository-name
   ordercare`), build and push the image per the command block at the top of
   `deploy/Dockerfile` — **include `--platform linux/amd64`** if building on an Apple
   Silicon Mac, already in that command block, don't drop it.
2. **Secrets Manager:** store `ANTHROPIC_API_KEY` and `RDS_DATABASE_URL` as secrets at
   the ARNs referenced in `task-definition.json`'s `secrets` block (or update those
   ARNs to match wherever they're actually stored).
3. **IAM:** create the two roles referenced in `task-definition.json`
   (`ordercareEcsExecutionRole`, `ordercareEcsTaskRole`) — execution role needs ECR
   pull + CloudWatch Logs write + Secrets Manager read. Task role needs
   `bedrock:InvokeModel` scoped to `amazon.titan-embed-text-v2:0` —
   `rds_retriever.py` calls Bedrock Titan Text Embeddings V2 at request time
   (Session 6, moved off local `sentence-transformers`/`torch` to fix an
   AgentCore image-size limit; see `S6/session-6-live-demo.md`'s Known
   issues). No longer the "stays minimal, doesn't call other AWS services"
   role it originally was — `create_prereqs.sh` attaches this policy.
4. **CloudWatch:** create the log group referenced in the task definition
   (`/ecs/ordercare-session6`) before the task tries to write to it.
5. **Networking:** VPC + 2 subnets, a security group for the ALB (inbound 443/80 from
   the internet) and one for the ECS service (inbound only from the ALB's security
   group, on port 8000).
6. **ALB + target group:** target group's health check path is `/health` (per
   `deploy/app.py`), matching the container-level health check already in the task
   definition — both should agree, that's deliberate, not redundant: the container
   healthcheck lets ECS restart the task itself if it goes unhealthy, the ALB check
   controls whether traffic gets routed to it.
7. **ECS cluster + service:** Fargate cluster, register the task definition (with real
   values substituted), run it as a service behind the ALB/target group from step 6.
8. **Verify:** hit the ALB's DNS name at `/health` — should return `{"status": "ok",
   "known_customers": 4}` once mock_data.reset() has run. Then a real `/ticket` POST
   (see `S6/invocation-scripts/`).

## Teardown (same day — see `S6/session6-fixed-checklist.md`)

Service desired-count to 0 → delete service → delete cluster → delete ALB + target
group → optionally deregister the task definition. Leave the ECR image and log group
(near-zero cost, useful for the next redeploy in Session 8).
