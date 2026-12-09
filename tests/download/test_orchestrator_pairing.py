"""Paired-audiobook import deferral helpers (pending both-request detection)."""

from types import SimpleNamespace

from shelfmark.core.user_db import UserDB
from shelfmark.download import orchestrator
from shelfmark.download.orchestrator import (
    _defer_ebook_for_paired_audiobook,
    _paired_audiobook_state,
    _pending_audiobook_request_row,
)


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


def test_pending_both_request_blocks_ebook_import_until_audiobook_side_fulfilled(
    tmp_path, monkeypatch
):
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
    _db, user, _req = _setup_pending_both(tmp_path, monkeypatch)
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


def test_paired_state_blocks_then_releases_as_both_sides_land(tmp_path, monkeypatch):
    db, user, req = _setup_pending_both(tmp_path, monkeypatch)
    task = SimpleNamespace(
        task_id="t-ebook",
        request_id=req["id"],
        user_id=user["id"],
        title="Pairing Book",
        author="Pair Author",
        content_type="ebook",
        added_time=0,
        status_message=None,
    )

    ready, pair, _status = _paired_audiobook_state(task)
    assert ready is False
    assert pair is None

    db.update_request(
        req["id"],
        release_data={
            "ebook": {"source": "prowlarr", "source_id": "eb-1"},
            "audiobook": {"source": "prowlarr", "source_id": "ab-1"},
        },
    )
    ready, _pair, _status = _paired_audiobook_state(task)
    assert ready is True


def test_pair_matched_by_request_id_outside_the_time_window(monkeypatch):
    ebook_task = SimpleNamespace(
        task_id="eb-1",
        request_id=42,
        user_id=7,
        title="Pairing Book",
        author="Pair Author",
        content_type="ebook",
        added_time=1000.0,
    )
    audiobook_task = SimpleNamespace(
        task_id="ab-1",
        request_id=42,
        user_id=7,
        title="Pairing Book",
        author="Pair Author",
        content_type="audiobook",
        added_time=1000.0 + 86400.0,
    )
    monkeypatch.setattr(
        orchestrator.book_queue,
        "get_status",
        lambda: {"queued": {"ab-1": audiobook_task}},
    )

    assert orchestrator._find_audiobook_pair(ebook_task) is audiobook_task


def test_deferral_requeues_task_instead_of_blocking(tmp_path, monkeypatch):
    _db, user, req = _setup_pending_both(tmp_path, monkeypatch)
    task = SimpleNamespace(
        task_id="t-ebook",
        request_id=req["id"],
        user_id=user["id"],
        title="Pairing Book",
        author="Pair Author",
        content_type="ebook",
        added_time=0,
        status_message=None,
    )
    requeued = {}

    def fake_enqueue_existing(task_id, *, priority=None):
        requeued["task_id"] = task_id
        requeued["priority"] = priority
        return True

    monkeypatch.setattr(orchestrator.book_queue, "enqueue_existing", fake_enqueue_existing)
    monkeypatch.setattr(orchestrator, "_EBOOK_DEFER_RECHECK_SECONDS", 0)
    cancel_flag = SimpleNamespace(is_set=lambda: False)
    statuses = []

    deferred = _defer_ebook_for_paired_audiobook(
        task, cancel_flag, lambda status, message: statuses.append((status, message))
    )

    assert deferred is True
    assert requeued["task_id"] == "t-ebook"
    assert statuses == [("resolving", "Waiting for audiobook import")]
