"""
RAG retriever over the mock policy-doc set. Chroma (in-memory, rebuilt
fresh every process run — no persistence, matching mock_data.py's reset()
philosophy) + sentence-transformers for embeddings.

Retrieval is traceable on purpose: every query prints which doc(s) were
used and their distance score, so grounding is checkable, not claimed. An
"honest gap" is a real return value, not a fallback message bolted on
afterward — if nothing scores above the threshold, retrieve() returns no
chunks at all, and the caller is expected to say so rather than guess.
"""

import glob
import os

import chromadb
from chromadb.utils import embedding_functions

POLICY_DOCS_DIR = os.path.join(os.path.dirname(__file__), "policy_docs")
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
TOP_K = 2

# Chroma's default space here is cosine distance: 0 = identical, 2 = opposite.
# Anything above this is treated as "not actually relevant" rather than
# forced into an answer.
HONEST_GAP_DISTANCE = 0.65


class PolicyRetriever:
    def __init__(self):
        self._client = chromadb.EphemeralClient()
        self._embed_fn = embedding_functions.SentenceTransformerEmbeddingFunction(model_name=EMBEDDING_MODEL)
        self._collection = self._client.get_or_create_collection(name="policy_docs", embedding_function=self._embed_fn)
        self._load_docs()

    def embed(self, text: str) -> list[float]:
        """Exposes the same embedding space retrieval itself uses, so
        cache/semantic_cache.py's similarity check reflects real retrieval
        semantics instead of a second, inconsistent embedding model."""
        return self._embed_fn([text])[0]

    def _load_docs(self) -> None:
        paths = sorted(glob.glob(os.path.join(POLICY_DOCS_DIR, "*.md")))
        ids, docs = [], []
        for path in paths:
            with open(path) as f:
                docs.append(f.read().strip())
            ids.append(os.path.basename(path))
        self._collection.upsert(ids=ids, documents=docs)

    def retrieve(self, question: str, k: int = TOP_K) -> list[dict]:
        result = self._collection.query(query_texts=[question], n_results=k)
        chunks = []
        for doc_id, text, distance in zip(result["ids"][0], result["documents"][0], result["distances"][0]):
            if distance <= HONEST_GAP_DISTANCE:
                chunks.append({"doc_id": doc_id, "text": text, "distance": distance})

        if chunks:
            for c in chunks:
                print(f"  [RAG] used {c['doc_id']} (distance={c['distance']:.3f})")
        else:
            print(f"  [RAG] no doc scored above threshold for {question!r} — honest gap")
        return chunks
