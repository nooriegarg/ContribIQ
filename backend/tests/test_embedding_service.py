import asyncio
import uuid
from unittest.mock import AsyncMock, MagicMock

from backend.services import embedding_service as svc


def test_chunk_id_is_stable_and_distinct():
    repo = uuid.uuid4()
    assert svc.chunk_id(repo, "a.py", 0) == svc.chunk_id(repo, "a.py", 0)
    assert svc.chunk_id(repo, "a.py", 0) != svc.chunk_id(repo, "b.py", 0)
    assert svc.chunk_id(repo, "a.py", 0) != svc.chunk_id(repo, "a.py", 1)
    assert svc.chunk_id(repo, "a.py", 0) != svc.chunk_id(uuid.uuid4(), "a.py", 0)


def _run(monkeypatch, repo, files):
    session = MagicMock()
    session.connection = AsyncMock()
    session.execute = AsyncMock()
    session.commit = AsyncMock()
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=session)
    ctx.__aexit__ = AsyncMock(return_value=False)
    monkeypatch.setattr(svc, "AsyncSessionLocal", lambda: ctx)
    monkeypatch.setattr(svc, "_embed", lambda texts: [[0.0] * 384 for _ in texts])
    asyncio.run(svc.embed_files(repo, files))
    return session.execute.await_args_list


def test_reembedding_uses_same_ids_and_upserts(monkeypatch):
    repo = uuid.uuid4()
    files = {"a.py": "x", "b.py": "y"}
    first = _run(monkeypatch, repo, files)
    second = _run(monkeypatch, repo, files)
    ids = lambda calls: [c.args[1]["id"] for c in calls]
    assert ids(first) == ids(second)
    assert len(set(ids(first))) == 2
    sql = str(first[0].args[0])
    assert "ON CONFLICT (id) DO UPDATE" in sql
    assert all(c.args[1]["chunk_index"] == 0 for c in first)
