"""
One-time migration + ingest script for the RDS-backed policy-doc vector
store (rds_retriever.py). Run this once against a freshly-provisioned RDS
PostgreSQL instance, before the deployed agent's first real query — not run
automatically on container start, matching mock_data.py's own explicit-not-
implicit reset() discipline elsewhere in this cohort.

Usage:
    RDS_DATABASE_URL=postgresql://user:pass@host:5432/dbname python rds_seed.py

or, with individual env vars:
    RDS_HOST=... RDS_DB=... RDS_USER=... RDS_PASSWORD=... python rds_seed.py

Reads the real ordercare/policy_docs/*.md set (one level up from deploy/) —
the same 7 documents retriever.py's local-Chroma path ingests, so the two
backends answer the same questions with the same source material and only
the storage/query layer differs.

Embeds via rds_retriever.embed_text — Amazon Bedrock Titan Text Embeddings
V2, the same model/dimension the deployed query path uses (rds_retriever.py's
own module docstring explains why this moved off local sentence-transformers
mid-Session-6). Query and document vectors must come from the same model to
be comparable at all; importing the shared function here, rather than
re-implementing the embedding call, is what guarantees that rather than
hoping the two stay in sync.

Table is DROPPED and recreated on every run, not just upserted — deliberate,
not an oversight: this is the migration that changed the vector column's
dimension (384 -> 1024) when the embedding model changed, and a stale-width
column can't hold the new vectors. Only 7 rows of mock policy content, fully
regenerable from policy_docs/*.md, so a full rebuild each run is cheap and
avoids ever silently running against a half-migrated schema.
"""

import glob
import os

import psycopg2
from psycopg2.extras import execute_values

from rds_retriever import EMBEDDING_DIM, embed_text

POLICY_DOCS_DIR = os.path.join(os.path.dirname(__file__), "..", "policy_docs")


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


def main() -> None:
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector;")
            cur.execute("DROP TABLE IF EXISTS policy_docs;")
            cur.execute(
                f"""
                CREATE TABLE policy_docs (
                    doc_id TEXT PRIMARY KEY,
                    text TEXT NOT NULL,
                    embedding VECTOR({EMBEDDING_DIM}) NOT NULL
                );
                """
            )
            # No IVFFlat/HNSW index — real-scale hygiene not needed for 7
            # rows. Same "right-sized for the mock data, not embarrassed
            # about it" reasoning the component map act makes about local
            # Chroma. Add one before this table's row count leaves "handful
            # of policy docs" territory, not before.

            paths = sorted(glob.glob(os.path.join(POLICY_DOCS_DIR, "*.md")))
            if not paths:
                raise RuntimeError(f"No policy docs found at {POLICY_DOCS_DIR} — check the path.")

            rows = []
            for path in paths:
                with open(path) as f:
                    text = f.read().strip()
                doc_id = os.path.basename(path)
                embedding = embed_text(text)
                rows.append((doc_id, text, embedding))

            execute_values(
                cur,
                # No ON CONFLICT needed — the table above is always freshly
                # dropped and recreated, so this insert never hits an
                # existing doc_id.
                "INSERT INTO policy_docs (doc_id, text, embedding) VALUES %s",
                rows,
                template="(%s, %s, %s::vector)",
            )
        conn.commit()
        print(f"Seeded {len(rows)} policy docs into RDS ({POLICY_DOCS_DIR}).")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
