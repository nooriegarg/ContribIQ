"""
Embedding service — chunks source files and stores vectors in PostgreSQL via pgvector.

fastembed model: BAAI/bge-small-en-v1.5 (384 dimensions, lightweight, CPU-friendly)
"""

import uuid
from typing import Any

from fastembed import TextEmbedding
from sqlalchemy import text

from backend.db.session import AsyncSessionLocal

_MODEL_NAME = "BAAI/bge-small-en-v1.5"
_DIMS = 384

_embedder: TextEmbedding | None = None

# Fixed namespace so chunk ids are stable across runs.
_CHUNK_NS = uuid.UUID("6f1d3c0e-5a7b-4c2e-9d41-2b8e7a9c5f10")


def chunk_id(repo_id: uuid.UUID, file_path: str, chunk_index: int) -> uuid.UUID:
    """Deterministic id for a chunk, so re-embedding hits the primary key."""
    return uuid.uuid5(_CHUNK_NS, f"{repo_id}:{file_path}:{chunk_index}")


def _get_embedder() -> TextEmbedding:
    global _embedder
    if _embedder is None:
        _embedder = TextEmbedding(model_name=_MODEL_NAME)
    return _embedder


def _embed(texts: list[str]) -> list[list[float]]:
    embedder = _get_embedder()
    return [vec.tolist() for vec in embedder.embed(texts)]


async def embed_files(
    repo_id: uuid.UUID,
    files: dict[str, str],
) -> dict[str, Any]:
    if not files:
        return {"repo_id": str(repo_id), "chunks_stored": 0}

    paths = list(files.keys())
    contents = [files[p] for p in paths]

    vectors = _embed(contents)

    async with AsyncSessionLocal() as session:
        # Register vector codec on the raw asyncpg connection before inserting
        raw_conn = await session.connection()
        await raw_conn.run_sync(
            lambda sync_conn: sync_conn.connection.run_async(
                __import__('pgvector.asyncpg', fromlist=['register_vector']).register_vector
            )
        )
        # Each file is embedded as a single chunk, so its index is always 0.
        chunk_index = 0
        for path, content, vector in zip(paths, contents, vectors):
            await session.execute(
                text(
                    "INSERT INTO code_chunks (id, repo_id, file_path, chunk_index, content, embedding) "
                    "VALUES (:id, :repo_id, :file_path, :chunk_index, :content, :embedding) "
                    "ON CONFLICT (id) DO UPDATE SET "
                    "content = EXCLUDED.content, embedding = EXCLUDED.embedding"
                ),
                {
                    "id": str(chunk_id(repo_id, path, chunk_index)),
                    "repo_id": str(repo_id),
                    "file_path": path,
                    "chunk_index": chunk_index,
                    "content": content,
                    "embedding": vector,
                },
            )
        await session.commit()

    return {"repo_id": str(repo_id), "chunks_stored": len(paths)}
