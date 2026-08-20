"""
RDS-backed replacement for the root `retriever.py`'s local-Chroma
`PolicyRetriever`, used only by the deployed variants (ECS / AgentCore) —
per direct instruction to move the vector store onto Amazon RDS for
PostgreSQL (with the pgvector extension) rather than the more expensive
Amazon OpenSearch Serverless option (see S6/session-6-outline.md's
component map act for the OpenSearch pros/cons this displaces).

Lives in deploy/, not at the repo root, deliberately: the root `retriever.py`
and `harnessed_agent.py` are Session 1-5's tagged, "mock data only, no real
database" reference code (per this repo's own CLAUDE.md), and stay
untouched. `harnessed_agent.TicketSession.__init__` gained one optional
`retriever=` parameter (Session 6 change) specifically so this class can be
injected at the deploy boundary without altering that code's default
behavior for every earlier session's caller.

Same public interface as retriever.py's PolicyRetriever — `retrieve(question,
k) -> list[{doc_id, text, distance}]`, same honest-gap-by-threshold
philosophy — so the agent's own control loop genuinely cannot tell which
backend it's talking to. That's this session's throughline applied to the
vector store specifically: the deploy target changed, the agent's logic
didn't.

Connection is read entirely from environment variables — never hardcoded —
matching the "Secrets Manager either way" note in the component map's
secrets row: RDS_DATABASE_URL (a full DSN) if set, otherwise
RDS_HOST/RDS_PORT/RDS_DB/RDS_USER/RDS_PASSWORD individually.

Documents are NOT ingested by this class. `rds_seed.py` is the one-time
migration/ingest step, run once against a provisioned RDS instance before
this is ever queried — an explicit, auditable step, not an implicit
first-query side effect, matching mock_data.py's own reset()-is-deliberate
discipline elsewhere in this cohort.

**Embedding model: Amazon Bedrock Titan Text Embeddings V2
(`amazon.titan-embed-text-v2:0`), 1024 dimensions, called over the network —
not `retriever.py`'s local `sentence-transformers`.** Changed mid-Session-6,
for a real reason, not a preference: `sentence-transformers` pulls in `torch`
as a hard dependency, and running it in-process was what blew every
AgentCore deploy target's image-size cap (750MB Direct Code Deploy, then 2GB
Container, confirmed against AWS's own quotas — see
S6/session-6-live-demo.md's Known issues for the full story). A hosted
embedding call removes `torch`/`sentence-transformers` from the deployed
container entirely; `retriever.py`'s local Chroma path is untouched and
still uses `sentence-transformers`, since it has no such constraint and
changing it would add an AWS dependency to `demo_cli.py` for no reason.

**Real consequence worth stating plainly, not glossed over: the local demo
path and the deployed path now use genuinely different embedding spaces.**
They were never guaranteed identical, but this makes the divergence
explicit rather than incidental. `rds_seed.py` must embed documents with
this same Titan model — a Chroma-seeded vector and an RDS-seeded vector are
not comparable, don't mix them.

**Unverified, flagged with the same discipline this session applies to its
other new infrastructure claims: written and reasoned through, not run
against a real RDS instance end-to-end with live traffic. Things to confirm
before this is trusted for the live session:**
1. **Engine version: use PostgreSQL 17.7.** Confirmed working with pgvector
   from prior real use, not a guess from AWS's general "pgvector supported
   from ~15.2/14.7/13.10/12.14 onward" documentation — provision the RDS
   instance on 17.7 specifically rather than defaulting to whatever the
   console suggests. Still confirm `CREATE EXTENSION vector;` isn't blocked
   by the instance's parameter group (some RDS parameter groups restrict
   extension creation) before trusting this for the live session.
2. **HONEST_GAP_DISTANCE = 0.65 is now a real unknown, not a probable
   transfer.** It was tuned empirically against Chroma's `all-MiniLM-L6-v2`
   cosine space (parent CLAUDE.md). Titan V2 is a different model with a
   different distance distribution — there's no reason to expect the same
   threshold cleanly separates covered from uncovered questions here.
   **Must** re-run the same 4-covered/2-uncovered test-question check
   `retriever.py`'s own tuning notes describe, against this real Titan +
   RDS path, before trusting it live. Treat 0.65 below as a placeholder
   starting point, not a carried-over verified value.
"""

import json
import os

import boto3
import psycopg2

EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
EMBEDDING_DIM = 1024
TOP_K = 2
HONEST_GAP_DISTANCE = 0.65  # PLACEHOLDER — unverified against Titan's distance space, see module docstring point 2

_bedrock_runtime = boto3.client("bedrock-runtime")


def embed_text(text: str) -> list[float]:
    """Shared by this class and rds_seed.py — both must embed through the
    same model/dimension or query and document vectors aren't comparable."""
    response = _bedrock_runtime.invoke_model(
        modelId=EMBEDDING_MODEL_ID,
        body=json.dumps({"inputText": text, "dimensions": EMBEDDING_DIM, "normalize": True}),
    )
    payload = json.loads(response["body"].read())
    return payload["embedding"]


def _connect():
    dsn = os.environ.get("RDS_DATABASE_URL")
    if dsn:
        return psycopg2.connect(dsn)
    return psycopg2.connect(
        host=os.environ["RDS_HOST"],
        port=os.environ.get("RDS_PORT", "5432"),
        dbname=os.environ["RDS_DB"],
        user=os.environ["RDS_USER"],
        password=os.environ["RDS_PASSWORD"],
        sslmode=os.environ.get("RDS_SSLMODE", "require"),
    )


class PolicyRetriever:
    """Drop-in replacement for retriever.py's PolicyRetriever — same class
    name, same method signature, deliberately, so a caller can import
    either one under the same name and never branch on which it got."""

    def retrieve(self, question: str, k: int = TOP_K) -> list[dict]:
        embedding = embed_text(question)
        try:
            conn = _connect()
        except (KeyError, psycopg2.OperationalError) as e:
            # Infra unavailable (no DSN configured, or RDS unreachable —
            # e.g. AgentCore's PUBLIC network mode has no path to a private
            # RDS instance, a real gap hit live this pass, see
            # S6/session-6-live-demo.md's Known issues), not a query bug.
            # Degrade to an honest gap so the agent still answers via its
            # MCP tools, rather than crashing the whole turn. Deliberately
            # narrow: does NOT catch errors raised once a connection exists
            # (e.g. a dimension mismatch), which are real bugs that should
            # still surface loudly, not be silently swallowed here.
            print(f"  [RAG/RDS] unavailable ({type(e).__name__}: {e}) — degrading to honest gap")
            return []

        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT doc_id, text, embedding <=> %s::vector AS distance
                    FROM policy_docs
                    ORDER BY embedding <=> %s::vector
                    LIMIT %s
                    """,
                    (embedding, embedding, k),
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        chunks = [
            {"doc_id": doc_id, "text": text, "distance": float(distance)}
            for doc_id, text, distance in rows
            if distance <= HONEST_GAP_DISTANCE
        ]

        if chunks:
            for c in chunks:
                print(f"  [RAG/RDS] used {c['doc_id']} (distance={c['distance']:.3f})")
        else:
            print(f"  [RAG/RDS] no doc scored above threshold for {question!r} — honest gap")
        return chunks
