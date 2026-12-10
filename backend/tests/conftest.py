import pytest

from backend import indexing


@pytest.fixture(autouse=True)
def no_indexing(monkeypatch):
    """Fake bids in tests must never reach the real search index."""
    monkeypatch.setattr(indexing, "remember", lambda docs: None)
