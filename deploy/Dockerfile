# Session 6: containerizes the real `ordercare` agent behind deploy/app.py's
# HTTP surface. Used for both deploy targets — ECS runs this image directly;
# AgentCore's `agentcore launch` builds its own image from
# deploy/agentcore/app.py using the same base dependencies. Keeping one
# Dockerfile here (ECS) and letting the AgentCore CLI manage its own build is
# deliberate, not an inconsistency — see deploy/agentcore/README.md.
#
# Build and push (ECS path), from the ordercare/ repo root:
#   docker build --platform linux/amd64 -f deploy/Dockerfile -t ordercare:latest .
#   docker tag ordercare:latest <account-id>.dkr.ecr.<region>.amazonaws.com/ordercare:latest
#   aws ecr get-login-password --region <region> | docker login --username AWS --password-stdin <account-id>.dkr.ecr.<region>.amazonaws.com
#   docker push <account-id>.dkr.ecr.<region>.amazonaws.com/ordercare:latest
#
# --platform linux/amd64 is REQUIRED when building on an Apple Silicon Mac —
# Fargate's default runtime platform is linux/x86_64, and without an explicit
# --platform flag, `docker build` on an M-series Mac produces an arm64 image
# that fails at container start on Fargate ("exec format error"), not at
# `docker build` or `docker push` time — a bad demo-day surprise if this is
# the first time the flag's absence gets noticed. If the ECS task definition
# is ever changed to a Graviton/ARM-based Fargate runtime, drop or flip this
# flag accordingly; don't carry it forward blindly if the target changes.
#
# Not run as part of this build pass — image build/push/deploy are real AWS
# actions, done by hand per S6/aws-prep-runbook.md, not by Claude.

FROM python:3.11-slim

WORKDIR /app

# System deps for sentence-transformers/chromadb's native wheels.
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt deploy/requirements-deploy.txt ./
RUN pip install --no-cache-dir -r requirements.txt -r requirements-deploy.txt

# Everything the agent needs at runtime: the harness, tools, RAG, tracing,
# mock data, policy docs, and this session's HTTP entrypoint. Deliberately
# not COPY . . — keeps eval/ and other dev-only content out of the image,
# smaller attack surface and faster builds.
COPY harnessed_agent.py llm_provider.py mcp_client.py mcp_server.py mock_data.py retriever.py tracing.py ./
COPY policy_docs/ ./policy_docs/
COPY deploy/app.py deploy/__init__.py ./deploy/

# rds_retriever.py is copied to /app top-level (not into deploy/), matching
# how harnessed_agent.py etc. sit flat at /app — deploy/app.py does `from
# rds_retriever import PolicyRetriever`, a top-level import, same pattern as
# `from harnessed_agent import TicketSession`. The root retriever.py (local
# Chroma) is still copied above too — it's harnessed_agent.py's own default
# fallback when no retriever is injected, used by anything that doesn't go
# through deploy/app.py or deploy/agentcore/app.py.
COPY deploy/rds_retriever.py ./

# Explicit, not relied-upon-implicitly: deploy/app.py does `from
# harnessed_agent import TicketSession`, a top-level module living in /app,
# not inside the deploy/ package. PYTHONPATH makes that resolve regardless
# of how the container's entrypoint is invoked.
ENV PYTHONPATH=/app

EXPOSE 8000

# mcp_server.py is launched as a subprocess by mcp_client.py using
# sys.executable + a relative path — must run from /app so that resolves.
CMD ["uvicorn", "deploy.app:app", "--host", "0.0.0.0", "--port", "8000"]
