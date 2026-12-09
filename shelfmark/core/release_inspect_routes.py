"""Pre-download release inspection: list a release's files and plan a multi-book split."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeoutError
from typing import TYPE_CHECKING, Any

from flask import jsonify, request

from shelfmark.core.api_errors import error_response
from shelfmark.core.logger import setup_logger
from shelfmark.core.utils import is_audiobook
from shelfmark.download.postprocess.packs import PackFile, PackPlan, plan_pack
from shelfmark.download.postprocess.policy import (
    get_supported_audiobook_formats,
    get_supported_formats,
)
from shelfmark.release_sources import get_handler

if TYPE_CHECKING:
    from collections.abc import Callable

    from flask import Flask
    from werkzeug.wrappers import Response

logger = setup_logger(__name__)

_INSPECT_ERRORS = (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError)
NOT_INSPECTABLE_REASON = "This source cannot list the release's files before downloading"
# Inspection runs before queueing, so a slow .torrent fetch (Prowlarr proxying
# a throttling tracker) must not hold the download click hostage. On timeout
# the caller downloads without the pack review; the fetch keeps running in
# the background and warms the torrent cache for the actual download.
_INSPECT_TIMEOUT_SECONDS = 10.0


def _serialize_plan(plan: PackPlan) -> dict[str, Any]:
    return {
        "is_pack": plan.is_pack,
        "ignored": plan.ignored,
        "books": [
            {
                "title": book.title,
                "series_position": book.series_position,
                "year": book.year,
                "files": book.files,
            }
            for book in plan.books
        ],
    }


def _known_single_file(data: dict[str, Any]) -> bool:
    """True when the release payload already proves it contains exactly one file.

    Search results from torrent indexers carry a file count (e.g. torznab
    ``files``); for those, fetching the .torrent just to confirm there is
    no pack to split is wasted seconds on every download click.
    """
    extra = data.get("extra") if isinstance(data.get("extra"), dict) else {}
    containers = [data, extra]
    torznab = extra.get("torznab_attrs")
    if isinstance(torznab, dict):
        containers.append(torznab)
    for container in containers:
        for key in ("files", "file_count"):
            value = container.get(key)
            if value in {1, "1"}:
                return True
    return False


def inspect_release(data: dict[str, Any]) -> dict[str, Any]:
    """Build the inspect response for a release payload (same shape as a download)."""
    if _known_single_file(data):
        return {
            "inspected": False,
            "reason": "Single-file release (inspection skipped)",
            "files": [],
            "plan": None,
        }
    source = str(data["source"])
    handler = get_handler(source)
    try:
        executor = ThreadPoolExecutor(max_workers=1)
        try:
            files: list[PackFile] | None = executor.submit(handler.list_files, data).result(
                timeout=_INSPECT_TIMEOUT_SECONDS
            )
        except FuturesTimeoutError:
            logger.warning(
                "Inspection timed out after %ss for %s release %s; downloading without pack review",
                _INSPECT_TIMEOUT_SECONDS,
                source,
                data.get("source_id"),
            )
            return {
                "inspected": False,
                "reason": "Inspection timed out; downloading without pack review",
                "files": [],
                "plan": None,
            }
        finally:
            executor.shutdown(wait=False)
    except _INSPECT_ERRORS as exc:
        logger.warning(
            "Could not list files for %s release %s: %s", source, data.get("source_id"), exc
        )
        return {"inspected": False, "reason": str(exc), "files": [], "plan": None}

    if files is None:
        return {"inspected": False, "reason": NOT_INSPECTABLE_REASON, "files": [], "plan": None}

    content_type = data.get("content_type")
    supported = (
        get_supported_audiobook_formats()
        if is_audiobook(content_type if isinstance(content_type, str) else None)
        else get_supported_formats()
    )
    series_name = data.get("series_name")
    author_name = data.get("author")
    plan = plan_pack(
        files,
        supported_extensions=set(supported),
        series_name=series_name if isinstance(series_name, str) else None,
        author_name=author_name if isinstance(author_name, str) else None,
    )
    return {
        "inspected": True,
        "reason": None,
        "files": [{"path": f.path, "size": f.size} for f in files],
        "plan": _serialize_plan(plan),
    }


def register_release_inspect_routes(
    app: Flask,
    login_required: Callable[..., Any],
    *,
    policy_gate: Callable[[dict[str, Any]], tuple[Response, int] | None] | None = None,
) -> None:
    """Register POST /api/releases/inspect.

    `policy_gate` is given the validated payload and returns the refusal response
    for a user whose request policy does not let them see the release, or None.
    Listing a release's files reaches the source through shared credentials, so
    the gate runs before the handler is asked anything.
    """

    @app.route("/api/releases/inspect", methods=["POST"])
    @login_required
    def api_inspect_release() -> Response | tuple[Response, int]:
        """Inspect a release for the pack review."""
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return jsonify({"error": "No data provided"}), 400
        if not data.get("source_id"):
            return jsonify({"error": "source_id is required"}), 400
        if not data.get("source"):
            return jsonify({"error": "source is required"}), 400
        try:
            get_handler(str(data["source"]))
        except ValueError as exc:
            return error_response(str(exc), 400)
        if policy_gate is not None:
            refusal = policy_gate(data)
            if refusal is not None:
                return refusal
        return jsonify(inspect_release(data))
