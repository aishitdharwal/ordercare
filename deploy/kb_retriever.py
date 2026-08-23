"""
Bedrock Knowledge Base-backed retriever (Session 6, Assignment 3 S2.3) —
the real migration off deploy/rds_retriever.py's hand-rolled RDS query,
onto Amazon Bedrock Knowledge Bases' managed `Retrieve` API, backed by
Aurora PostgreSQL with pgvector (plain RDS, what rds_retriever.py used, is
NOT a supported Knowledge Bases vector store — this has to be Aurora
specifically, a real infra change, not a config flag).

Same public interface as retriever.py / rds_retriever.py's PolicyRetriever
— retrieve(question, k) -> list[{doc_id, text, distance}], same
honest-gap-by-threshold philosophy — so harnessed_agent.py's control loop
still can't tell which backend it's talking to.

What's genuinely different from rds_retriever.py, not just a rename:
  - Ingestion is no longer this repo's own embed-and-INSERT (rds_seed.py).
    A Bedrock Knowledge Base owns chunking + embedding + upsert against its
    data source (an S3 bucket holding policy_docs/*.md, per AWS's supported
    KB data-source types — Knowledge Bases doesn't ingest from a local
    filesystem directly). See kb_setup.md in this directory for the
    provisioning + sync steps; deliberately left for a human with real AWS
    access to run and verify, not faked here.
  - Query path uses the `Retrieve` API (bedrock-agent-runtime), which
    embeds the query text itself server-side — this class never calls the
    embedding model directly for retrieval, unlike rds_retriever.py.
  - Bedrock's `Retrieve` returns a relevanceScore (0-1, HIGHER is more
    relevant) per result, the opposite direction from Chroma's/pgvector's
    cosine DISTANCE (0 = identical).

**A real finding from testing against the live, ingested KB (WQLJRONOGI),
not a placeholder anymore: a hard score threshold does NOT separate
covered from uncovered questions on this 7-doc corpus.**

    "How do I cancel my subscription?" (COVERED -- subscription_cancellation.md
        is the right doc) -> top result scored 0.85 for the WRONG doc
        (account_suspension_appeals.md); the correct doc scored 0.34, third place.
    "Do I need to pay customs fees...?" (UNCOVERED -- no doc answers this)
        -> top two results scored 0.92 and 0.84 -- HIGHER than several
        genuinely-covered questions' own correct-doc scores.

No threshold value separates these distributions; they overlap almost
completely, and top-1 ranking itself is sometimes wrong. This does NOT
transfer from retriever.py's local Chroma/MiniLM setup, which cleanly
separated 4 covered vs. 2 uncovered test questions at
HONEST_GAP_DISTANCE=0.65 (see that file's own tuning notes) -- that result
is specific to that embedding model and corpus size, not a property of
"honest-gap-by-threshold" in general, and pretending otherwise would ship
a broken check.

**Design change, not a workaround: this class no longer filters by
score.** It returns the top-k chunks unfiltered, tagged with their real
score for transparency in logs/traces, and defers the "does this actually
answer the question" judgment to the model itself -- the exact mechanism
`harnessed_agent.build_system_prompt` already instructs ("If the attached
policy context doesn't actually answer the question, say so honestly
rather than inventing a number... Never state a day count, fee, or
percentage that isn't in the retrieved context"). This shifts honest-gap
from a retrieval-layer cutoff to a model-level grounding check for this
backend specifically. **Verify this actually holds before a live demo** --
it was checked against the customs-fees case only (see kb_setup.md's own
verification log), not exhaustively re-run across every fixture.

Migration verification (per the brief's explicit instruction not to trust
"still returns answers" as proof the new path is actually running): point
this class at an EMPTY or unsynced Knowledge Base and confirm `retrieve()`
returns nothing / errors -- same "point the old retriever at an empty
table" technique rds_retriever.py names, ported to this backend.
"""

import json
import os

import boto3

TOP_K = 2
_CACHE_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"

_bedrock_agent_runtime = boto3.client(
    "bedrock-agent-runtime", region_name=os.environ.get("AWS_REGION", "ap-south-1")
)


class PolicyRetriever:
    """Drop-in replacement for retriever.py's PolicyRetriever, same class
    name/signature convention as rds_retriever.py — a caller imports
    whichever backend under this name and never branches on which it got."""

    def __init__(self, knowledge_base_id: str | None = None):
        self.knowledge_base_id = knowledge_base_id or os.environ["BEDROCK_KB_ID"]

    def embed(self, text: str) -> list[float]:
        """For cache/semantic_cache.py only — the KB's own Retrieve API
        embeds queries server-side and never exposes that vector, so the
        semantic cache calls this directly instead, same Titan model
        rds_retriever.py used, kept as its own client call rather than a
        shared import to avoid a hard dependency on the RDS deploy path
        from this one."""
        client = boto3.client("bedrock-runtime", region_name=os.environ.get("AWS_REGION", "ap-south-1"))
        resp = client.invoke_model(
            modelId=_CACHE_EMBEDDING_MODEL_ID,
            body=json.dumps({"inputText": text, "dimensions": 1024, "normalize": True}),
        )
        return json.loads(resp["body"].read())["embedding"]

    def retrieve(self, question: str, k: int = TOP_K) -> list[dict]:
        response = _bedrock_agent_runtime.retrieve(
            knowledgeBaseId=self.knowledge_base_id,
            retrievalQuery={"text": question},
            retrievalConfiguration={
                "vectorSearchConfiguration": {"numberOfResults": k}
            },
        )
        # No score-threshold filtering — see module docstring's "real
        # finding" section. Every result is returned; the model's own
        # grounding instruction (build_system_prompt) is what's expected to
        # decline when none of these actually answer the question.
        chunks = []
        for result in response.get("retrievalResults", []):
            score = result.get("score", 0.0)
            location = result.get("location", {}).get("s3Location", {})
            doc_id = os.path.basename(location.get("uri", "unknown"))
            chunks.append({
                "doc_id": doc_id,
                "text": result.get("content", {}).get("text", ""),
                "distance": round(1.0 - score, 4),  # keep the "distance, lower=better" convention every caller expects
            })

        if chunks:
            for c in chunks:
                print(f"  [RAG/KB] attached {c['doc_id']} (distance={c['distance']:.3f}, unfiltered — model judges relevance)")
        else:
            print(f"  [RAG/KB] Knowledge Base returned zero results for {question!r}")
        return chunks
