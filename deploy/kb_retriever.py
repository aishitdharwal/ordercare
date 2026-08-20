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
    cosine DISTANCE (0 = identical). HONEST_GAP_MIN_SCORE below is a
    placeholder in score-space, same "must be re-tuned against the real
    backend's own distribution before trusting it live" caveat
    rds_retriever.py names for its own threshold — Bedrock's relevance
    scoring is a different, unpublished distribution, not something to
    assume carries over from either prior threshold.

Migration verification (per the brief's explicit instruction not to trust
"still returns answers" as proof the new path is actually running): the
honest gap check below is a real, distinguishing signal — point this class
at an EMPTY or unsynced Knowledge Base and every query should honest-gap,
same as rds_retriever.py's own "point the old retriever at an empty table"
verification technique, ported to this backend.
"""

import json
import os

import boto3

TOP_K = 2
_CACHE_EMBEDDING_MODEL_ID = "amazon.titan-embed-text-v2:0"
HONEST_GAP_MIN_SCORE = 0.40  # PLACEHOLDER — unverified against this KB's real relevance-score distribution, see module docstring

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
        chunks = []
        for result in response.get("retrievalResults", []):
            score = result.get("score", 0.0)
            if score < HONEST_GAP_MIN_SCORE:
                continue
            location = result.get("location", {}).get("s3Location", {})
            doc_id = os.path.basename(location.get("uri", "unknown"))
            chunks.append({
                "doc_id": doc_id,
                "text": result.get("content", {}).get("text", ""),
                "distance": round(1.0 - score, 4),  # keep the "distance, lower=better" convention every caller expects
            })

        if chunks:
            for c in chunks:
                print(f"  [RAG/KB] used {c['doc_id']} (distance={c['distance']:.3f})")
        else:
            print(f"  [RAG/KB] no doc scored above threshold for {question!r} — honest gap")
        return chunks
