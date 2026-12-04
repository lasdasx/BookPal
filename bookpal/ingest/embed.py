"""Stage 3: embed every passage locally with fastembed (no API key, runs offline after the first download).

Outputs:
  embeddings.npy        float32 array, one L2-normalised row per passage, in passage order
  embeddings.meta.json  model, dimensions, the passage ids in row order, and a hash of the texts,
                        so a stale file (passages changed since embedding) is detected
"""

import hashlib
import json
import os
from pathlib import Path

import numpy as np

from bookpal.books import Book

MODEL = "BAAI/bge-small-en-v1.5"
# Small batches keep memory low: a batch of 256 passages (fastembed's default) at up to 512 tokens
# each needs several GB for the attention buffers and got the process killed on a 14 GB laptop.
BATCH_SIZE = 16
THREADS = 4
CACHE_DIR = Path(os.environ.get("BOOKPAL_MODEL_CACHE", Path.home() / ".cache" / "bookpal" / "fastembed"))


def load_passages(book: Book) -> list[dict]:
    return json.loads(book.passages_path.read_text(encoding="utf-8"))["passages"]


def texts_hash(passages: list[dict]) -> str:
    h = hashlib.sha256()
    for p in passages:
        h.update(p["id"].encode())
        h.update(b"\0")
        h.update(p["text"].encode())
        h.update(b"\0")
    return h.hexdigest()


def model():
    from fastembed import TextEmbedding  # imported here: it is slow to import and only this stage needs it
    return TextEmbedding(MODEL, cache_dir=str(CACHE_DIR), threads=THREADS)


def normalise(vectors: np.ndarray) -> np.ndarray:
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


def embed_query(m, query: str) -> np.ndarray:
    return normalise(np.array(list(m.query_embed([query])), dtype=np.float32))[0]


def search(m, book: Book, query: str, bookmark: int, k: int = 3) -> list[tuple[float, dict]]:
    """Top-k passages similar to the query, from passages at or before the bookmark only."""
    passages = load_passages(book)
    vectors = np.load(book.embeddings_path)
    allowed = np.array([p["order"] <= bookmark for p in passages])
    scores = np.where(allowed, vectors @ embed_query(m, query), -np.inf)
    top = np.argsort(-scores)[:k]
    return [(float(scores[i]), passages[i]) for i in top if np.isfinite(scores[i])]


def run(book: Book) -> None:
    passages = load_passages(book)
    m = model()
    vectors = normalise(np.array(list(m.passage_embed([p["text"] for p in passages], batch_size=BATCH_SIZE)), dtype=np.float32))

    if vectors.shape[0] != len(passages) or not np.all(np.isfinite(vectors)):
        raise ValueError(f"bad embeddings: shape {vectors.shape} for {len(passages)} passages")
    np.save(book.embeddings_path, vectors)
    book.embeddings_meta_path.write_text(json.dumps({
        "model": MODEL,
        "dimensions": int(vectors.shape[1]),
        "normalised": True,
        "passages_sha256": texts_hash(passages),
        "passage_ids": [p["id"] for p in passages],
    }, indent=1) + "\n", encoding="utf-8")
    print(f"embed: {vectors.shape[0]} passages x {vectors.shape[1]} dims with {MODEL}")


def check(book: Book) -> None:
    """Fail if the embeddings no longer match passages.json."""
    passages = load_passages(book)
    meta = json.loads(book.embeddings_meta_path.read_text(encoding="utf-8"))
    vectors = np.load(book.embeddings_path)
    if meta["passages_sha256"] != texts_hash(passages) or meta["passage_ids"] != [p["id"] for p in passages]:
        raise ValueError("embeddings are stale: passages.json changed since they were made; re-run embed")
    if vectors.shape != (len(passages), meta["dimensions"]):
        raise ValueError(f"embeddings shape {vectors.shape} does not match {len(passages)} passages")
