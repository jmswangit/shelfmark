"""Paired-audiobook import deferral helpers (pending both-request detection)."""

from types import SimpleNamespace

from shelfmark.core.user_db import UserDB
from shelfmark.download.orchestrator import _pending_audiobook_request_row


def _setup_pending_both(tmp_path, monkeypatch):
    monkeypatch.setenv("CONFIG_DIR", str(tmp_path))
    db = UserDB(str(tmp_path / "users.db"))
    db.initialize()
    user = db.create_user(username="alice", role="user")
    req = db.create_request(
        user_id=user["id"],
        source_hint="*",
        content_type="both",
        request_level="book",
        policy_mode="request_book",
        book_data={
            "title": "Pairing Book",
            "author": "Pair Author",
            "provider": "hardcover",
            "provider_id": "999",
            "content_type": "both",
        },
        release_data=None,
        status="pending",
    )
    return db, user, req


def test_pending_both_request_blocks_ebook_import_until_audiobook_side_fulfilled(tmp_path, monkeypatch):
    db, user, req = _setup_pending_both(tmp_path, monkeypatch)
    task = SimpleNamespace(
        task_id="t-ebook",
        request_id=req["id"],
        user_id=user["id"],
        title="Pairing Book",
        author="Pair Author",
        content_type="ebook",
        added_time=0,
    )

    row = _pending_audiobook_request_row(task)
    assert row is not None
    assert row["id"] == req["id"]

    db.update_request(
        req["id"],
        release_data={
            "ebook": {"source": "prowlarr", "source_id": "eb-1"},
            "audiobook": {"source": "prowlarr", "source_id": "ab-1"},
        },
    )
    assert _pending_audiobook_request_row(task) is None


def test_no_pending_both_request_means_no_deferral(tmp_path, monkeypatch):
    db, user, req = _setup_pending_both(tmp_path, monkeypatch)
    other_task = SimpleNamespace(
        task_id="t-other",
        request_id=None,
        user_id=user["id"],
        title="Unrelated Book",
        author="Someone Else",
        content_type="ebook",
        added_time=0,
    )
    assert _pending_audiobook_request_row(other_task) is None
