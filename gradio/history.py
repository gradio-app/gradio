"""Durable run history in an HF Hub bucket."""

from __future__ import annotations

import asyncio
import json
import logging
import mimetypes
import os
import re
import secrets
import tempfile
import threading
import time
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Annotated, Any, NamedTuple
from urllib.parse import unquote, urlparse

import anyio
import anyio.to_thread
import fastapi
import gradio_client.utils as client_utils
import httpx2
from fastapi import Depends, Path, Query, Request
from huggingface_hub import HfApi
from pydantic import BaseModel

from gradio import oauth, processing_utils
from gradio.utils import get_space, get_upload_folder, is_in_or_equal

logger = logging.getLogger(__name__)


SCHEMA_VERSION = 2

_MAX_LIST_PATHS = 5000
MAX_RECORDS_PER_PAGE = 200

MAX_REMOTE_ASSET_BYTES = 64 * 1024 * 1024

BUCKET_ID_RE = re.compile(r"^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-][a-zA-Z0-9_./-]*$")
RECORD_ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
SEGMENT_PATTERN = r"^[A-Za-z0-9_.-]{1,80}$"
_SEGMENT_RE = re.compile(SEGMENT_PATTERN)


class HistoryError(Exception):
    """A history operation failed; ``status`` is the HTTP code to surface."""

    def __init__(self, message: str, status: int = 500):
        super().__init__(message)
        self.status = status


def validate_bucket_id(bucket_id: str) -> None:
    segments = (bucket_id or "").split("/")
    if not BUCKET_ID_RE.fullmatch(bucket_id or "") or any(
        seg in {"", ".", ".."} for seg in segments
    ):
        raise ValueError("invalid bucket id")


def validate_segment(segment: str) -> None:
    """Reject anything that is not a single safe path segment."""
    if not _SEGMENT_RE.fullmatch(segment or "") or segment in {".", ".."}:
        raise ValueError("invalid path segment")


def sanitize_segment(value: Any, fallback: str = "app") -> str:
    """Coerce arbitrary text into a safe, stable path segment."""
    slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", str(value or "")).strip("-.")
    slug = slug[:80].strip("-.")
    return slug or fallback


def new_record_id() -> str:
    """Timestamp-prefixed id that sorts chronologically under a stable clock."""
    return f"{time.time_ns():020d}{secrets.token_hex(4)}"


def now_utc_iso() -> str:
    """Millisecond precision, matching the browser's `Date.toISOString()`."""
    now = datetime.now(UTC)
    return f"{now:%Y-%m-%dT%H:%M:%S}.{now.microsecond // 1000:03d}Z"


@dataclass
class HistoryRecord:
    """One run of one endpoint."""

    record_id: str
    endpoint: str
    inputs: Any = None
    outputs: Any = None
    started_at: str = ""
    schema_version: int = SCHEMA_VERSION

    def to_json_bytes(self) -> bytes:
        return json.dumps(asdict(self), ensure_ascii=False, default=str).encode("utf-8")

    @classmethod
    def from_json_bytes(cls, data: bytes) -> HistoryRecord:
        d = json.loads(data)
        version = d.get("schema_version", SCHEMA_VERSION)
        if not isinstance(version, int) or version > SCHEMA_VERSION:
            raise ValueError(f"unsupported record schema version {version!r}")
        known = set(cls.__dataclass_fields__)
        return cls(**{k: v for k, v in d.items() if k in known})


def is_trusted_local_path(path: str) -> bool:
    if not isinstance(path, str) or not path:
        return False
    try:
        if not os.path.isfile(path):
            return False
        return is_in_or_equal(os.path.realpath(path), get_upload_folder())
    except Exception:
        return False


_FILE_URL_MARKERS = ("/gradio_api/file=", "/file=")


def extract_local_file_path(value) -> str | None:
    """Resolve a file node to a trusted local path, or None."""
    if not isinstance(value, dict):
        return None
    src = value.get("path") or value.get("url") or ""
    if not isinstance(src, str) or not src:
        return None
    for marker in _FILE_URL_MARKERS:
        idx = src.find(marker)
        if idx != -1:
            src = unquote(src[idx + len(marker) :].split("?", 1)[0])
            break
    return src if is_trusted_local_path(src) else None


def extract_remote_url(value) -> str | None:
    """A file node whose payload lives on another origin, or None."""
    if not isinstance(value, dict):
        return None
    src = value.get("url") or value.get("path") or ""
    if not isinstance(src, str) or not src:
        return None
    parsed = urlparse(src)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        return None
    return src


async def fetch_remote_asset(url: str) -> tuple[bytes, str] | None:
    """Download a remote asset through gradio's SSRF-protected client, or None."""
    try:
        response = await processing_utils.async_ssrf_protected_get(url)
        if response.status_code != 200:
            return None
        data = response.content
        if len(data) > MAX_REMOTE_ASSET_BYTES:
            logger.debug("history: remote asset over size cap: %s", url)
            return None
        if not data:
            return None
        content_type = response.headers.get("content-type", "").split(";", 1)[0].strip()
        return data, content_type or "application/octet-stream"
    except Exception:
        logger.debug("history: remote asset fetch failed for %s", url, exc_info=True)
        return None


@dataclass
class PendingAsset:
    """An asset to store: a local file to upload, or bytes in hand."""

    local_path: str | None = None
    data: bytes | None = None


class HistoryTarget(NamedTuple):
    """Where history goes: which bucket, whose credential, which app."""

    bucket: str
    token: str
    app_id: str
    endpoint: str | None = None

    @classmethod
    def build(cls, bucket: str, token: str, app_id: str) -> HistoryTarget:
        validate_bucket_id(bucket)
        validate_segment(app_id)
        return cls(bucket, token, app_id)


def _api(target: HistoryTarget) -> HfApi:
    return HfApi(token=target.token)


def _storage(target: HistoryTarget) -> httpx2.Client:
    """A client for the viewer's Spaces storage, whose paths are relative to
    this Space's folder in it."""
    return httpx2.Client(
        base_url=target.endpoint or "",
        headers={"Authorization": f"Bearer {target.token}"},
        timeout=60,
    )


def _storage_error(res: httpx2.Response, what: str) -> HistoryError:
    try:
        detail = res.json().get("error") or res.text
    except Exception:
        detail = res.text
    status = res.status_code if res.status_code in (401, 403, 404, 413) else 502
    return HistoryError(f"{what}: {detail}", status)


def _storage_put(client: httpx2.Client, path: str, data: bytes | str) -> None:
    """Write one file, from bytes or a local path, retrying once when busy."""
    content_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
    for attempt in range(2):
        if isinstance(data, bytes):
            res = client.put(
                f"/files/{path}", content=data, headers={"Content-Type": content_type}
            )
        else:
            with open(data, "rb") as fh:
                res = client.put(
                    f"/files/{path}", content=fh, headers={"Content-Type": content_type}
                )
        if res.status_code == 503 and attempt == 0:
            try:
                delay = float(res.headers.get("Retry-After", 1))
            except ValueError:
                delay = 1.0
            time.sleep(min(delay, 30))
            continue
        break
    if res.status_code not in (200, 201):
        raise _storage_error(res, f"could not save {path}")


RUNS_PREFIX = "runs"
ASSETS_PREFIX = "assets"


def record_path(app_id: str, endpoint: str, record_id: str) -> str:
    validate_segment(endpoint)
    validate_segment(record_id)
    return f"{RUNS_PREFIX}/{app_id}/{endpoint}/{record_id}.json"


def asset_prefix(app_id: str, endpoint: str, record_id: str) -> str:
    validate_segment(endpoint)
    validate_segment(record_id)
    return f"{ASSETS_PREFIX}/{app_id}/{endpoint}/{record_id}/"


_ensured: set[tuple[str, str]] = set()
_ensure_lock = threading.Lock()

_LIST_CACHE_TTL = 30.0
_LIST_CACHE_MAX = 64
_list_cache: OrderedDict[tuple[str, str, str, int], tuple[float, list]] = OrderedDict()
_list_lock = threading.Lock()


def _invalidate_list_cache(bucket: str, app_id: str) -> None:
    with _list_lock:
        for key in [k for k in _list_cache if k[1] == bucket and k[2] == app_id]:
            _list_cache.pop(key, None)


def ensure_bucket(target: HistoryTarget) -> None:
    """Create the bucket if it does not exist; new ones default to private."""
    key = (target.token, target.bucket)
    with _ensure_lock:
        if key in _ensured:
            return
        try:
            _api(target).create_bucket(target.bucket, private=True, exist_ok=True)
        except Exception as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status == 401:
                raise HistoryError("invalid token", 401) from e
            if status == 403:
                raise HistoryError(
                    f"missing manage-repos scope for {target.bucket}", 403
                ) from e
            raise HistoryError(f"bucket create failed: {e}", 502) from e
        _ensured.add(key)


def verify_writable(target: HistoryTarget) -> None:
    """Confirm the token can write to the bucket, by writing and deleting a file.

    `create_bucket(exist_ok=True)` succeeds for an existing bucket even when the
    token can only read it, so it can't tell a read-only token from one that can
    save runs.
    """
    path = f".gradio/write-check-{secrets.token_hex(8)}"
    api = _api(target)
    try:
        api.batch_bucket_files(bucket_id=target.bucket, add=[(b"", path)])
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status == 401:
            raise HistoryError("invalid token", 401) from e
        if status == 403:
            raise HistoryError(f"token cannot write to {target.bucket}", 403) from e
        raise HistoryError(f"write check failed: {e}", 502) from e
    try:
        api.batch_bucket_files(bucket_id=target.bucket, delete=[path])
    except Exception:
        logger.debug("history: write check cleanup failed", exc_info=True)


def save_record(
    target: HistoryTarget,
    record: HistoryRecord,
    assets: dict[str, PendingAsset] | None = None,
) -> None:
    """Write *record*, uploading its assets first. The JSON is the commit marker."""
    validate_segment(record.record_id)
    validate_segment(record.endpoint)

    adds: list[tuple[Any, str]] = []
    if assets:
        prefix = asset_prefix(target.app_id, record.endpoint, record.record_id)
        for filename, pending in assets.items():
            validate_segment(filename)
            path_in_repo = f"{prefix}{filename}"
            if pending.data is not None:
                adds.append((pending.data, path_in_repo))
            elif is_trusted_local_path(pending.local_path or ""):
                adds.append((pending.local_path, path_in_repo))
            else:
                logger.warning(
                    "history: skipping asset %s — untrusted path %r",
                    filename,
                    pending.local_path,
                )
                continue

    record_file = (
        record.to_json_bytes(),
        record_path(target.app_id, record.endpoint, record.record_id),
    )
    if target.endpoint:
        with _storage(target) as client:
            try:
                for data, path in [*adds, record_file]:
                    _storage_put(client, path, data)
            except Exception as e:
                for _, path in adds:
                    try:
                        client.delete(f"/files/{path}")
                    except Exception:
                        logger.debug("history: cleanup delete failed", exc_info=True)
                if isinstance(e, HistoryError):
                    raise
                raise HistoryError(f"save_record failed: {e}", 502) from e
        _invalidate_list_cache(target.bucket, target.app_id)
        return

    ensure_bucket(target)
    api = _api(target)
    try:
        if adds:
            api.batch_bucket_files(bucket_id=target.bucket, add=adds)
        api.batch_bucket_files(bucket_id=target.bucket, add=[record_file])
    except Exception as e:
        if adds:
            try:
                _api(target).batch_bucket_files(
                    bucket_id=target.bucket, delete=[p for _, p in adds]
                )
            except Exception:
                logger.debug("history: cleanup delete failed", exc_info=True)
        raise HistoryError(f"save_record failed: {e}", 502) from e

    _invalidate_list_cache(target.bucket, target.app_id)


def list_records(target: HistoryTarget, limit: int = 50) -> list[HistoryRecord]:
    """The newest *limit* records for this app."""
    limit = max(1, min(int(limit), MAX_RECORDS_PER_PAGE))
    cache_key = (target.token, target.bucket, target.app_id, limit)
    now = time.monotonic()
    with _list_lock:
        hit = _list_cache.get(cache_key)
        if hit is not None and (now - hit[0]) < _LIST_CACHE_TTL:
            _list_cache.move_to_end(cache_key)
            return list(hit[1])
    prefix = f"{RUNS_PREFIX}/{target.app_id}/"
    paths = [p for p in _list_paths(target, prefix) if p.endswith(".json")]
    paths.sort(key=lambda p: p.rsplit("/", 1)[-1], reverse=True)
    selected = paths[:limit]
    if not selected:
        return []
    records: list[HistoryRecord] = []
    for path, blob in _download_many(target, selected):
        try:
            records.append(HistoryRecord.from_json_bytes(blob))
        except Exception:
            logger.debug("history: skipping unreadable record %s", path)
    records.sort(key=lambda r: r.record_id, reverse=True)
    with _list_lock:
        _list_cache[cache_key] = (time.monotonic(), list(records))
        _list_cache.move_to_end(cache_key)
        while len(_list_cache) > _LIST_CACHE_MAX:
            _list_cache.popitem(last=False)
    return records


def get_asset_bytes(
    target: HistoryTarget, endpoint: str, record_id: str, filename: str
) -> tuple[bytes, str]:
    validate_segment(filename)
    path = f"{asset_prefix(target.app_id, endpoint, record_id)}{filename}"
    ct = mimetypes.guess_type(path)[0] or "application/octet-stream"
    try:
        return _download_bytes(target, path), ct
    except HistoryError:
        raise
    except Exception as e:
        raise HistoryError(f"asset download failed: {e}", 502) from e


def _list_paths(target: HistoryTarget, prefix: str) -> list[str]:
    """File paths under *prefix*, capped. Nothing there yet is not an error."""
    if target.endpoint:
        return _list_storage_paths(target, prefix)
    paths: list[str] = []
    try:
        for item in _api(target).list_bucket_tree(
            target.bucket, prefix=prefix, recursive=True
        ):
            if getattr(item, "type", "file") == "directory" or not getattr(
                item, "path", ""
            ):
                continue
            paths.append(item.path)
            if len(paths) >= _MAX_LIST_PATHS:
                logger.warning("history: listing for %s hit the path cap", prefix)
                break
    except Exception as e:
        status = getattr(getattr(e, "response", None), "status_code", None)
        if status == 404:
            return []
        raise HistoryError(
            f"could not list {prefix}: {e}", status if status in (401, 403) else 502
        ) from e
    return paths


def _list_storage_paths(target: HistoryTarget, prefix: str) -> list[str]:
    paths: list[str] = []
    cursor = None
    with _storage(target) as client:
        while True:
            params = {"prefix": prefix, "limit": 1000}
            if cursor:
                params["cursor"] = cursor
            res = client.get("/files", params=params)
            if res.status_code == 404:
                return []
            if res.status_code != 200:
                raise _storage_error(res, f"could not list {prefix}")
            body = res.json()
            paths.extend(f["path"] for f in body.get("files", []))
            cursor = body.get("cursor")
            if len(paths) >= _MAX_LIST_PATHS:
                logger.warning("history: listing for %s hit the path cap", prefix)
                return paths[:_MAX_LIST_PATHS]
            if not cursor:
                return paths


def _download_many(target: HistoryTarget, paths: list[str]) -> list[tuple[str, bytes]]:
    if target.endpoint:
        with (
            _storage(target) as client,
            ThreadPoolExecutor(MAX_CONCURRENT_WRITES) as pool,
        ):
            responses = pool.map(lambda p: client.get(f"/files/{p}"), paths)
            return [
                (path, res.content)
                for path, res in zip(paths, responses, strict=True)
                if res.status_code == 200
            ]
    out: list[tuple[str, bytes]] = []
    with tempfile.TemporaryDirectory() as tmp:
        pairs = [(p, os.path.join(tmp, f"{i}.json")) for i, p in enumerate(paths)]
        try:
            _api(target).download_bucket_files(
                bucket_id=target.bucket,
                files=[*pairs],
                token=target.token,
            )
        except Exception:
            logger.debug("history: bulk record download failed", exc_info=True)
            return []
        for path, local in pairs:
            try:
                with open(local, "rb") as fh:
                    out.append((path, fh.read()))
            except Exception:
                continue
    return out


def _download_bytes(target: HistoryTarget, path_in_repo: str) -> bytes:
    if target.endpoint:
        with _storage(target) as client:
            res = client.get(f"/files/{path_in_repo}")
        if res.status_code == 404:
            raise HistoryError(path_in_repo, 404)
        if res.status_code != 200:
            raise _storage_error(res, f"could not download {path_in_repo}")
        return res.content
    with tempfile.TemporaryDirectory() as tmp:
        local = os.path.join(tmp, os.path.basename(path_in_repo))
        try:
            _api(target).download_bucket_files(
                bucket_id=target.bucket,
                files=[(path_in_repo, local)],
                token=target.token,
            )
        except Exception as e:
            status = getattr(getattr(e, "response", None), "status_code", None)
            if status == 404:
                raise HistoryError(path_in_repo, 404) from e
            raise
        if not os.path.exists(local):
            raise HistoryError(path_in_repo, 404)
        with open(local, "rb") as fh:
            return fh.read()


def _ext_from(local_path: str | None, content_type: str | None) -> str:
    ext = os.path.splitext(local_path or "")[1]
    if ext and len(ext) <= 12 and re.fullmatch(r"\.[A-Za-z0-9]+", ext):
        return ext
    if content_type:
        ext = mimetypes.guess_extension(content_type.split(";", 1)[0].strip())
        if ext:
            return ext
    return ".bin"


def _is_asset_node(node: Any) -> bool:
    """A gradio file node, or a url-only node as a workflow canvas emits."""
    if client_utils.is_file_obj(node):
        return True
    return isinstance(node, dict) and isinstance(node.get("url"), str)


async def externalize_assets(
    tree: Any,
    counter: list[int] | None = None,
) -> tuple[Any, dict[str, PendingAsset]]:
    """Replace file nodes with asset filenames, capturing their bytes."""
    if counter is None:
        counter = [0]
    assets: dict[str, PendingAsset] = {}

    def _next_filename(path: str, content_type: str) -> str:
        counter[0] += 1
        return f"a{counter[0]:03d}{_ext_from(path, content_type)}"

    async def _capture(node: Any) -> Any:
        local = extract_local_file_path(node)
        if local is not None:
            content_type = _content_type_of(node, local)
            filename = _next_filename(local, content_type)
            assets[filename] = PendingAsset(
                local_path=local,
            )
            return {"__asset__": filename}
        remote = extract_remote_url(node)
        if remote is not None:
            fetched = await fetch_remote_asset(remote)
            if fetched is not None:
                data, content_type = fetched
                suggested_name = urlparse(remote).path.rsplit("/", 1)[-1]
                content_type = _content_type_of(node, remote) or content_type
                filename = _next_filename(suggested_name, content_type)
                assets[filename] = PendingAsset(data=data)
                return {"__asset__": filename}
        return node

    rewritten = await client_utils.async_traverse(tree, _capture, _is_asset_node)
    return rewritten, assets


def _content_type_of(node, path_or_url: str) -> str:
    if isinstance(node, dict):
        m = node.get("mime_type") or node.get("mime")
        if isinstance(m, str) and m:
            return m
    return mimetypes.guess_type(path_or_url)[0] or "application/octet-stream"


BUCKET_HEADER = "x-gradio-history-bucket"

# Spaces storage: the Space page hands the frontend a short-lived token for the
# viewer's own storage, which it sends on each request. HF_STORAGE_ENDPOINT
# takes it as a bearer token and keeps this Space's files in their own folder.
# The Space never learns who the viewer is.
SPACES_STORAGE_TOKEN_HEADER = "x-hf-viewer-token"
# Not a bucket: a label that keeps the list cache apart from real buckets.
SPACES_STORAGE_LABEL = "spaces-storage"
SPACES_STORAGE_APP_ID = "gradio"
MAX_CONCURRENT_WRITES = 8


def init_history_state(app) -> None:
    """Attach the per-app state the recorder and the read routes share."""
    app.state.history_write_limiter = anyio.CapacityLimiter(MAX_CONCURRENT_WRITES)
    app.state.history_tasks = set()


def app_id_of(blocks) -> str:
    """The folder this app's runs are filed under; re-minted on restart."""
    return sanitize_segment(getattr(blocks, "app_id", None) or "app")


def _fastapi_request(request) -> Any | None:
    """Unwrap a `gr.Request` to the underlying fastapi request, if there is one."""
    if request is None:
        return None
    if isinstance(request, list):
        request = request[0] if request else None
        if request is None:
            return None
    inner = getattr(request, "request", None)
    return inner if inner is not None else request


def app_from_request(request) -> Any | None:
    """The gradio ``App`` serving *request*."""
    raw = _fastapi_request(request)
    return getattr(raw, "app", None) if raw is not None else None


HISTORY_TOKEN_COOKIE = "gradio-history-token"


def token_cookie_names(app) -> tuple[str, str]:
    """The cookies holding a visitor's own HF token for run history.

    The same pair the login cookies use: one for HTTPS, which also reaches an
    app embedded in another site's iframe, and one for plain-HTTP local use.
    Both are named for this app instance, so no other app on the host gets them.
    """
    return (
        f"{HISTORY_TOKEN_COOKIE}-{app.cookie_id}",
        f"{HISTORY_TOKEN_COOKIE}-unsecure-{app.cookie_id}",
    )


def set_token_cookies(response: fastapi.Response, app, token: str) -> None:
    """Keep *token* in this browser for the rest of its session."""
    secure_name, unsecure_name = token_cookie_names(app)
    response.set_cookie(
        key=secure_name, value=token, httponly=True, samesite="none", secure=True
    )
    response.set_cookie(key=unsecure_name, value=token, httponly=True)


def delete_token_cookies(response: fastapi.Response, app) -> None:
    """Forget this browser's token, on disconnect or sign-out."""
    secure_name, unsecure_name = token_cookie_names(app)
    response.delete_cookie(
        key=secure_name, path="/", httponly=True, samesite="none", secure=True
    )
    response.delete_cookie(key=unsecure_name, path="/", httponly=True)


def check_same_origin(request: Request) -> None:
    """Refuse a cross-site request to a route that sets or clears the token.

    Gradio's CORS lets other origins call its API with the visitor's cookies, so
    without this another site could plant its own token in a visitor's browser
    and have their runs saved to its bucket. Browsers always send Origin on these
    POSTs; clients that aren't browsers send none and carry no visitor cookies.
    """
    origin = request.headers.get("origin")
    if origin is None:
        return
    host = request.headers.get("x-forwarded-host") or request.headers.get("host")
    host = (host or "").split(",")[0].strip().lower()
    if not host or urlparse(origin).netloc.lower() != host:
        raise fastapi.HTTPException(403, "cross-origin request")
    content_type = request.headers.get("content-type", "")
    if content_type.split(";")[0].strip().lower() != "application/json":
        raise fastapi.HTTPException(415, "expected application/json")


def _token_from_cookies(raw, app) -> str | None:
    if app is None or not getattr(app, "cookie_id", None):
        return None
    try:
        for name in token_cookie_names(app):
            token = raw.cookies.get(name)
            if isinstance(token, str) and token:
                return token
    except Exception:
        pass
    return None


def resolve_token(request, app=None) -> str | None:
    """The caller's own HF token, for reading and writing their bucket.

    Their OAuth token on a Space (elsewhere OAuth is mocked, with a token the
    Hub rejects), else the token they gave the app for run history. Signing in
    wins, so a revoked or expired pasted token can't block it. The host's
    locally saved token is only for Workflow's write-token holder; a request's
    origin never grants it. Imported lazily because `gradio.workflow`
    imports this module.
    """
    from gradio.workflow import _get_locally_saved_hf_token, _request_has_write_token

    raw = _fastapi_request(request)
    if raw is None:
        return None
    if get_space() is not None:
        try:
            info = oauth._get_valid_oauth_info_from_session(raw.session)
        except Exception:
            info = None
        token = (info or {}).get("access_token")
        if isinstance(token, str) and token:
            return token
    token = _token_from_cookies(raw, app or getattr(raw, "app", None))
    if token:
        return token
    if _request_has_write_token(raw):
        return _get_locally_saved_hf_token()
    return None


def require_token(request: Request) -> str:
    """The caller's HF token, or 401."""
    token = resolve_token(request)
    if not token:
        raise fastapi.HTTPException(
            401, "sign in or add an access token to use run history"
        )
    return token


def spaces_storage_available() -> bool:
    return bool(os.getenv("HF_STORAGE_ENDPOINT"))


def spaces_storage_target(request) -> HistoryTarget | None:
    """The viewer's Spaces storage, when this request carries their token."""
    endpoint = os.getenv("HF_STORAGE_ENDPOINT")
    raw = _fastapi_request(request)
    if not endpoint or raw is None:
        return None
    try:
        token = raw.headers.get(SPACES_STORAGE_TOKEN_HEADER)
    except Exception:
        return None
    if not token:
        return None
    # A fixed app id, unlike the per-restart one, so history survives restarts.
    return HistoryTarget(SPACES_STORAGE_LABEL, token, SPACES_STORAGE_APP_ID, endpoint)


def resolve_bucket_id(blocks, request, explicit: str | None = None) -> str | None:
    """Which bucket this run belongs in, resolved per request."""
    if explicit:
        return explicit
    raw = _fastapi_request(request)
    header = None
    if raw is not None:
        try:
            header = raw.headers.get(BUCKET_HEADER)
        except Exception:
            header = None
    if header:
        return header.strip()
    return os.getenv("GRADIO_HISTORY_BUCKET") or getattr(blocks, "history_bucket", None)


def resolve_target(
    app,
    request,
    *,
    bucket_id: str | None = None,
    app_id: str | None = None,
) -> HistoryTarget | None:
    """The history target for this caller, or None if history is off."""
    blocks = app.get_blocks()
    if not getattr(blocks, "run_history", True):
        return None
    spaces = spaces_storage_target(request)
    if spaces is not None:
        return spaces
    bucket = resolve_bucket_id(blocks, request, bucket_id)
    if not bucket:
        return None
    token = resolve_token(request, app)
    if token is None:
        return None
    try:
        return HistoryTarget.build(bucket, token, app_id or app_id_of(blocks))
    except ValueError:
        logger.debug("history: ignoring invalid bucket id %r", bucket)
        return None


def endpoint_key(api_name: str | None, fn_index: int | None) -> str:
    """The path segment a run is filed under: the endpoint it ran."""
    if api_name:
        return sanitize_segment(str(api_name).lstrip("/"), fallback="endpoint")
    if fn_index is not None:
        return f"fn-{int(fn_index)}"
    return "endpoint"


async def record_run(
    app,
    *,
    request,
    inputs: Any,
    outputs: Any,
    api_name: str | None = None,
    fn_index: int | None = None,
    endpoint: str | None = None,
    started_at: str | None = None,
    bucket_id: str | None = None,
    app_id: str | None = None,
) -> HistoryRecord | None:
    """Persist one run. Returns the stored record, or None if nothing was written."""
    target = resolve_target(app, request, bucket_id=bucket_id, app_id=app_id)
    if target is None:
        return None

    record = HistoryRecord(
        record_id=new_record_id(),
        endpoint=endpoint or endpoint_key(api_name, fn_index),
        started_at=started_at or now_utc_iso(),
        inputs=None,
        outputs=None,
    )

    counter = [0]
    record.inputs, assets = await externalize_assets(inputs, counter)
    record.outputs, output_assets = await externalize_assets(outputs, counter)
    merged: dict[str, PendingAsset] = {**assets, **output_assets}

    limiter: anyio.CapacityLimiter = app.state.history_write_limiter
    async with limiter:
        await anyio.to_thread.run_sync(save_record, target, record, merged)
    return record


def schedule_record_run(app, **kwargs) -> None:
    """Record a run without making the caller wait for the Hub."""
    try:
        limiter = app.state.history_write_limiter
    except AttributeError:
        return
    if limiter.borrowed_tokens >= limiter.total_tokens:
        logger.debug("history: write pool saturated, dropping record")
        return

    async def _run() -> None:
        try:
            await record_run(app, **kwargs)
        except HistoryError as exc:
            logger.warning("history: could not record run: %s", exc)
        except Exception:
            logger.warning("history: could not record run", exc_info=True)

    try:
        task = asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        return
    tasks = getattr(app.state, "history_tasks", None)
    if tasks is None:
        return
    tasks.add(task)
    task.add_done_callback(tasks.discard)


async def offload(fn, *args):
    """Run a blocking Hub call off the event loop, surfacing its status."""
    try:
        return await anyio.to_thread.run_sync(fn, *args)
    except HistoryError as exc:
        raise fastapi.HTTPException(exc.status, str(exc)) from exc


def get_target(
    request: Request,
    bucket: Annotated[str, Query(min_length=3, max_length=200)],
) -> HistoryTarget:
    """The viewer's Spaces storage, else the bucket named on this request,
    addressed with the caller's token."""
    spaces = spaces_storage_target(request)
    if spaces is not None:
        return spaces
    token = require_token(request)
    blocks = request.app.get_blocks()
    try:
        return HistoryTarget.build(bucket, token, app_id_of(blocks))
    except ValueError as exc:
        raise fastapi.HTTPException(422, "invalid bucket id") from exc


TargetDep = Annotated[HistoryTarget, Depends(get_target)]


TokenDep = Annotated[str, Depends(require_token)]


RecordId = Annotated[str, Path(pattern=RECORD_ID_PATTERN)]


Segment = Annotated[str, Path(pattern=SEGMENT_PATTERN)]


class ConnectBody(BaseModel):
    bucket_id: str
    # The caller's own HF token, kept in a cookie once the bucket connects.
    token: str | None = None
