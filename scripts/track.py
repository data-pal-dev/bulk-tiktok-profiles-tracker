#!/usr/bin/env python3
"""Daily TikTok profile tracker powered by the Datapal API.

Give the agent TikTok profiles to follow. Each run makes two batched calls:

1. ``POST /v1/tiktok/profiles/info``    -> follower count per profile
2. ``POST /v1/tiktok/profiles/videos``  -> latest video and its likes per profile

Snapshots are stored in SQLite. The first run saves a baseline; every later
run reports, for each profile, followers gained/lost since the previous
snapshot and likes gained on that profile's latest video.

Python 3.9+ standard library only -- no pip install required.

Usage:
    export DATAPAL_API_KEY=...
    python3 scripts/track.py track @khaby.lame @charlidamelio @mrbeast
    python3 scripts/track.py track examples/profiles.txt

The API key is read from ``DATAPAL_API_KEY`` only and is never written to the
database, reports, or error messages.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, TextIO, Tuple
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

__version__ = "2.0.0"

DEFAULT_API_URL = "https://api.datapal.dev"
DEFAULT_DATA_DIR = ".tiktok-tracker"
BATCH_LIMIT = 25
POLL_INTERVAL_SECONDS = 2.0
POLL_TIMEOUT_SECONDS = 180.0
REQUEST_TIMEOUT_SECONDS = 90.0
INFO_ENDPOINT = "/v1/tiktok/profiles/info"
VIDEOS_ENDPOINT = "/v1/tiktok/profiles/videos"
EMPTY = "\u2014"


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------


class TrackerError(Exception):
    """Base class for expected, user-facing errors."""


class InputError(TrackerError):
    """Invalid profile input or list file."""


class ConfigError(TrackerError):
    """Invalid CLI/environment configuration."""


class ApiError(TrackerError):
    """Datapal API or transport failure."""

    def __init__(
        self,
        code: str,
        message: str,
        http_status: Optional[int] = None,
        batch_id: Optional[str] = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.batch_id = batch_id


# ---------------------------------------------------------------------------
# Small utilities
# ---------------------------------------------------------------------------


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso_z(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_iso(value: Any) -> Optional[datetime]:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    try:
        if text.endswith(("Z", "z")):
            text = text[:-1] + "+00:00"
        dt = datetime.fromisoformat(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except (ValueError, TypeError):
        return None


_COUNT_RE = re.compile(r"^\s*([+-]?\d+(?:\.\d+)?)\s*([kKmMbB]?)\s*$")


def to_int(value: Any) -> int:
    """Best-effort non-negative integer, accepting 12, '12', '2.1M', etc."""
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float):
        if math.isnan(value) or math.isinf(value):
            return 0
        return max(0, int(round(value)))
    if isinstance(value, str):
        match = _COUNT_RE.match(value)
        if not match:
            return 0
        multiplier = {"": 1.0, "k": 1e3, "m": 1e6, "b": 1e9}[match.group(2).lower()]
        try:
            return max(0, int(round(float(match.group(1)) * multiplier)))
        except (ValueError, OverflowError):
            return 0
    try:
        return max(0, int(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def emit(stream: TextIO, text: str) -> None:
    stream.write(text if text.endswith("\n") else text + "\n")


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        return max(0.0, float(raw))
    except ValueError:
        return default


def chunked(sequence: Sequence[Any], size: int) -> Iterable[Sequence[Any]]:
    for start in range(0, len(sequence), size):
        yield sequence[start : start + size]


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------


def resolve_data_dir(arg: Optional[str]) -> Path:
    value = arg or os.environ.get("TIKTOK_TRACKER_DATA_DIR") or DEFAULT_DATA_DIR
    return Path(value).expanduser()


def resolve_api_url(arg: Optional[str]) -> str:
    # An explicitly supplied empty value is an error, not a silent fallback.
    if arg is not None:
        source = arg
    else:
        env_value = os.environ.get("DATAPAL_API_URL")
        source = DEFAULT_API_URL if env_value is None else env_value
    raw = source.strip()
    if not raw:
        raise ConfigError("API URL must not be empty.")
    parsed = urlparse.urlparse(raw)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ConfigError(
            f"Invalid API URL {raw!r}: expected an http(s) URL such as {DEFAULT_API_URL}."
        )
    return raw.rstrip("/")


def get_api_key() -> str:
    key = os.environ.get("DATAPAL_API_KEY", "").strip()
    if not key:
        raise ConfigError(
            "DATAPAL_API_KEY is not set. Export your Datapal API key in the shell "
            "(create one at https://datapal.dev/dashboard/keys). Do not paste keys into chat."
        )
    return key


# ---------------------------------------------------------------------------
# Target normalization
# ---------------------------------------------------------------------------


USERNAME_RE = re.compile(r"^[a-z0-9_.]{1,30}$")
PROFILE_PATH_RE = re.compile(r"^/@([^/]+)(?:/.*)?$")
SKIP_TOKEN_RE = re.compile(r"^(?:[-*\u2022]+|\d+[.)])$")


def normalize_username(token: str) -> str:
    """Normalize a handle, @handle, or TikTok profile/video URL to a username."""
    raw = (token or "").strip().strip("\"'")
    if not raw:
        raise InputError("empty handle")
    candidate = raw
    if raw.startswith("@"):
        candidate = raw[1:]
    elif "tiktok.com" in raw.lower() and ("/" in raw or "?" in raw):
        url = raw if re.match(r"^https?://", raw, re.I) else "https://" + raw.lstrip("/")
        parsed = urlparse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if not (host == "tiktok.com" or host.endswith(".tiktok.com")):
            raise InputError("not a tiktok.com profile URL")
        path = urlparse.unquote(parsed.path or "")
        match = PROFILE_PATH_RE.match(path)
        if not match:
            raise InputError("URL has no /@username profile path (short share links are not supported)")
        candidate = match.group(1)
    candidate = candidate.strip().lower()
    if not USERNAME_RE.match(candidate):
        raise InputError("not a valid TikTok username")
    return candidate


def tokenize_text(text: str, *, strip_inline_comments: bool = False) -> List[str]:
    tokens: List[str] = []
    for raw_line in text.splitlines():
        line = raw_line
        if strip_inline_comments:
            line = re.sub(r"\s+#.*$", "", line)
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            line = re.sub(r"^(?:[-*\u2022]+|\d+[.)])\s+", "", line)
        for piece in re.split(r"[,;\s]+", line):
            token = piece.strip().strip("\"'")
            if not token or token.startswith("#") or SKIP_TOKEN_RE.match(token):
                continue
            tokens.append(token)
    return tokens


def expand_targets(raw_args: Sequence[str], stdin: Optional[TextIO]) -> List[str]:
    tokens: List[str] = []
    for arg in raw_args:
        if arg == "-":
            if stdin is None:
                raise InputError("cannot read targets from stdin")
            tokens.extend(tokenize_text(stdin.read(), strip_inline_comments=True))
            continue
        # Anything explicitly prefixed with "@" is a handle, even if it looks
        # like a filename (e.g. @user.txt) or contains a slash (@name/).
        if arg.strip().strip("\"'").startswith("@"):
            tokens.extend(tokenize_text(arg, strip_inline_comments=False))
            continue
        path = Path(arg).expanduser()
        url_like = bool(re.match(r"^[a-z][a-z0-9+.-]*://", arg, re.I)) or "tiktok.com" in arg.lower()
        looks_like_path = not url_like and (
            os.sep in arg
            or arg.startswith("~")
            or arg.lower().endswith((".txt", ".csv", ".list", ".md"))
        )
        if path.is_dir():
            raise InputError(f"list path is a directory, not a file: {arg}")
        if path.is_file():
            try:
                text = path.read_text(encoding="utf-8-sig")
            except OSError as exc:
                raise InputError(f"could not read list file {arg}: {exc}") from None
            tokens.extend(tokenize_text(text, strip_inline_comments=True))
        elif looks_like_path and not path.exists():
            raise InputError(f"list file not found: {arg}")
        else:
            tokens.extend(tokenize_text(arg, strip_inline_comments=False))
    return tokens


def parse_targets(raw_args: Sequence[str], stdin: Optional[TextIO] = None) -> List[str]:
    """Expand files/arguments, normalize handles, dedupe preserving order."""
    if not raw_args:
        raise InputError(
            "No TikTok profiles provided. Pass handles, @handles, profile URLs, "
            "or a list file (one handle per line)."
        )
    tokens = expand_targets(raw_args, stdin)
    unique: List[str] = []
    seen = set()
    problems: List[str] = []
    for token in tokens:
        try:
            username = normalize_username(token)
        except InputError as exc:
            problems.append(f"{token!r}: {exc}")
            continue
        if username not in seen:
            seen.add(username)
            unique.append(username)
    if problems:
        raise InputError("Invalid profile input(s):\n  - " + "\n  - ".join(problems))
    if not unique:
        raise InputError(
            "No TikTok profiles found in the input. Pass handles, @handles, profile URLs, or a list file."
        )
    return unique


# ---------------------------------------------------------------------------
# Datapal API client
# ---------------------------------------------------------------------------


STATUS_CODE_DEFAULTS = {
    400: "invalid_input",
    401: "unauthorized",
    404: "not_found",
    429: "rate_limited",
}


def _error_from_body(body: bytes, status: int) -> Tuple[str, str]:
    code = STATUS_CODE_DEFAULTS.get(status, f"http_{status}")
    message = f"HTTP {status}"
    text = body.decode("utf-8", "replace").strip() if body else ""
    if text:
        try:
            parsed = json.loads(text)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict):
                code = str(err.get("code") or code)
                message = str(err.get("message") or message)
            elif isinstance(err, str):
                code = err or code
                message = str(parsed.get("message") or message)
            elif isinstance(parsed.get("message"), str):
                message = parsed["message"]
        elif parsed is None:
            message = text[:300]
    return code, message


class DatapalClient:
    """Minimal Datapal REST client with bounded batch polling (no POST retries)."""

    def __init__(
        self,
        api_url: str,
        api_key: str,
        *,
        timeout: float = REQUEST_TIMEOUT_SECONDS,
        poll_interval: Optional[float] = None,
        poll_timeout: Optional[float] = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ConfigError("DATAPAL_API_KEY is required for API calls.")
        self.api_url = api_url.rstrip("/")
        self._api_key = api_key
        self.timeout = timeout
        self.poll_interval = (
            env_float("TIKTOK_TRACKER_POLL_INTERVAL", POLL_INTERVAL_SECONDS)
            if poll_interval is None
            else max(0.0, poll_interval)
        )
        self.poll_timeout = (
            env_float("TIKTOK_TRACKER_POLL_TIMEOUT", POLL_TIMEOUT_SECONDS)
            if poll_timeout is None
            else max(0.0, poll_timeout)
        )
        self.sleep_fn = sleep_fn

    def __repr__(self) -> str:  # never expose the key
        return f"DatapalClient(api_url={self.api_url!r})"

    def _scrub(self, text: str) -> str:
        cleaned = str(text)
        if self._api_key:
            cleaned = cleaned.replace(self._api_key, "[redacted]")
        cleaned = re.sub(r"(?i)Bearer\s+\S+", "Bearer [redacted]", cleaned)
        return cleaned

    def _request_json(self, method: str, path: str, payload: Any = None) -> Any:
        data = None
        if payload is not None:
            data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
            "User-Agent": f"bulk-tiktok-profiles-tracker/{__version__}",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        req = urlrequest.Request(
            self.api_url + path, data=data, headers=headers, method=method
        )
        try:
            with urlrequest.urlopen(req, timeout=self.timeout) as response:
                body = response.read()
                status = getattr(response, "status", 200)
        except urlerror.HTTPError as exc:
            try:
                body = exc.read()
            except Exception:
                body = b""
            finally:
                try:
                    exc.close()
                except Exception:
                    pass
            code, message = _error_from_body(body, exc.code)
            raise ApiError(code, self._scrub(message), http_status=exc.code) from None
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            raise ApiError("network_error", self._scrub(f"request failed: {reason}")) from None
        try:
            return json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            raise ApiError(
                "invalid_response", f"API returned non-JSON (HTTP {status})."
            ) from None

    def post_batch(self, endpoint: str, rows: List[Dict[str, Any]]) -> Dict[str, Any]:
        """POST a JSON array once, then poll if the batch is still running."""
        if not rows:
            raise ValueError("post_batch requires at least one row")
        response = self._request_json("POST", endpoint, rows)
        return self._wait_for_batch(response)

    def _wait_for_batch(self, response: Any) -> Dict[str, Any]:
        if not isinstance(response, dict):
            raise ApiError("invalid_response", "Batch response was not a JSON object.")
        status = str(response.get("status") or "").lower()
        if status in ("queued", "running"):
            batch_id = response.get("batch_id")
            if not batch_id:
                raise ApiError("invalid_response", "Running batch response had no batch_id.")
            deadline = time.monotonic() + self.poll_timeout
            last_error: Optional[ApiError] = None
            while status in ("queued", "running"):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    extra = f" Last polling error: {last_error.code}: {last_error.message}." if last_error else ""
                    raise ApiError(
                        "poll_timeout",
                        (
                            f"Batch {batch_id} did not finish within {self.poll_timeout:g}s "
                            f"(last status: {status}). It may still be running; do NOT re-POST it. "
                            f"Poll GET /v1/batches/{batch_id} later.{extra}"
                        ),
                        batch_id=str(batch_id),
                    )
                self.sleep_fn(min(self.poll_interval, remaining))
                try:
                    response = self._request_json("GET", f"/v1/batches/{batch_id}")
                    last_error = None
                except ApiError as exc:
                    if exc.code == "network_error" or (exc.http_status and exc.http_status >= 500):
                        last_error = exc
                        continue
                    raise
                if not isinstance(response, dict):
                    raise ApiError("invalid_response", "Batch poll response was not a JSON object.")
                status = str(response.get("status") or "").lower()
        if status not in ("completed", "failed"):
            raise ApiError("invalid_response", f"Unexpected batch status: {status!r}.")
        if not isinstance(response.get("items"), list):
            raise ApiError("invalid_response", "Batch response is missing the items list.")
        return response


# ---------------------------------------------------------------------------
# Response parsing
# ---------------------------------------------------------------------------


def items_by_index(response: Dict[str, Any]) -> Dict[int, Dict[str, Any]]:
    mapped: Dict[int, Dict[str, Any]] = {}
    items = response.get("items") if isinstance(response, dict) else None
    if not isinstance(items, list):
        return mapped
    for position, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        raw_index = item.get("index")
        index = to_int(raw_index) if raw_index is not None else position
        mapped[index] = item
    return mapped


def extract_item_error(item: Optional[Dict[str, Any]]) -> Tuple[str, str]:
    if not isinstance(item, dict):
        return "missing_item", "API returned no result for this input."
    err = item.get("error")
    if isinstance(err, dict):
        return str(err.get("code") or "item_failed"), str(err.get("message") or "Item failed.")
    if isinstance(err, str) and err.strip():
        return "item_failed", err
    return "item_failed", f"Item finished with status {item.get('status')!r}."


def parse_item_result(
    item: Optional[Dict[str, Any]],
    response: Dict[str, Any],
    *,
    require_videos_list: bool,
) -> Dict[str, Any]:
    if isinstance(item, dict) and item.get("status") == "ok" and isinstance(item.get("data"), dict):
        data = item["data"]
        if require_videos_list and not isinstance(data.get("videos"), list):
            return {
                "status": "error",
                "code": "invalid_response",
                "message": "Videos response was missing the videos list.",
            }
        return {"status": "ok", "data": data}
    code, message = extract_item_error(item)
    if item is None and str(response.get("status") or "").lower() == "failed":
        code, message = "batch_failed", "Batch failed without a result for this item."
    return {"status": "error", "code": code, "message": message}


def normalize_profile(data: Dict[str, Any], username: str) -> Dict[str, Any]:
    stats = data.get("stats") if isinstance(data.get("stats"), dict) else {}
    profile_url = data.get("url")
    if not isinstance(profile_url, str) or not profile_url.strip():
        profile_url = f"https://www.tiktok.com/@{username}"
    return {
        "followers": to_int(stats.get("followerCount")),
        "profile_url": profile_url,
    }


def normalize_latest_video(data: Dict[str, Any], username: str) -> Optional[Dict[str, Any]]:
    """Return the newest video in a profile's latest feed, or None."""
    raw_videos = data.get("videos") if isinstance(data, dict) else None
    if not isinstance(raw_videos, list):
        return None
    best: Optional[Dict[str, Any]] = None
    best_key: Optional[Tuple[float, int]] = None
    for index, raw in enumerate(raw_videos):
        if not isinstance(raw, dict):
            continue
        url = str(raw.get("url") or "")
        video_id = raw.get("videoId")
        video_id = str(video_id).strip() if video_id is not None else ""
        if not video_id:
            match = re.search(r"/video/(\d+)", url)
            if match:
                video_id = match.group(1)
        if not video_id:
            continue
        stats = raw.get("stats") if isinstance(raw.get("stats"), dict) else {}
        created_raw = raw.get("createdAt")
        created_dt = parse_iso(created_raw)
        created_ts = created_dt.timestamp() if created_dt else float("-inf")
        # Newest createdAt wins; ties go to the earlier item in the feed.
        key = (created_ts, -index)
        if best_key is None or key > best_key:
            best_key = key
            best = {
                "video_id": video_id,
                "url": url or f"https://www.tiktok.com/@{username}/video/{video_id}",
                "description": str(raw.get("description") or ""),
                "created_at": str(created_raw) if created_raw else None,
                "likes": to_int(stats.get("likeCount")),
            }
    return best


def fetch_info(client: DatapalClient, usernames: Sequence[str]) -> Dict[str, Dict[str, Any]]:
    results: Dict[str, Dict[str, Any]] = {}
    for batch in chunked(usernames, BATCH_LIMIT):
        response = client.post_batch(INFO_ENDPOINT, [{"username": u} for u in batch])
        mapped = items_by_index(response)
        for index, username in enumerate(batch):
            results[username] = parse_item_result(
                mapped.get(index), response, require_videos_list=False
            )
    return results


def fetch_videos(
    client: DatapalClient, usernames: Sequence[str]
) -> Tuple[Dict[str, Dict[str, Any]], Optional[Tuple[str, str]]]:
    results: Dict[str, Dict[str, Any]] = {}
    phase_error: Optional[Tuple[str, str]] = None
    for batch in chunked(usernames, BATCH_LIMIT):
        if phase_error is not None:
            for username in batch:
                results[username] = {
                    "status": "error",
                    "code": phase_error[0],
                    "message": phase_error[1],
                }
            continue
        rows = [{"username": u, "tab": "latest", "pages": 1} for u in batch]
        try:
            response = client.post_batch(VIDEOS_ENDPOINT, rows)
        except ApiError as exc:
            phase_error = (exc.code, exc.message)
            for username in batch:
                results[username] = {
                    "status": "error",
                    "code": exc.code,
                    "message": exc.message,
                }
            continue
        mapped = items_by_index(response)
        for index, username in enumerate(batch):
            results[username] = parse_item_result(
                mapped.get(index), response, require_videos_list=True
            )
    return results, phase_error


# ---------------------------------------------------------------------------
# Storage
# ---------------------------------------------------------------------------


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    captured_at TEXT NOT NULL,
    finished_at TEXT
);

CREATE TABLE IF NOT EXISTS snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL REFERENCES runs(id),
    username TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT,
    followers INTEGER,
    profile_url TEXT,
    latest_video_id TEXT,
    latest_video_url TEXT,
    latest_video_description TEXT,
    latest_video_created_at TEXT,
    latest_video_likes INTEGER,
    videos_error TEXT,
    UNIQUE(run_id, username)
);

CREATE INDEX IF NOT EXISTS idx_snapshots_user_run ON snapshots(username, run_id);
"""

SNAPSHOT_SQL = """
INSERT INTO snapshots (
    run_id, username, status, error_code, error_message, followers, profile_url,
    latest_video_id, latest_video_url, latest_video_description,
    latest_video_created_at, latest_video_likes, videos_error
) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
"""


def connect_db(data_dir: Path) -> sqlite3.Connection:
    data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(data_dir / "tracker.sqlite3"))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA_SQL)
    return conn


def persist_run(
    conn: sqlite3.Connection,
    usernames: Sequence[str],
    info_results: Dict[str, Dict[str, Any]],
    video_results: Dict[str, Dict[str, Any]],
    videos_phase_error: Optional[Tuple[str, str]],
    captured_at: str,
) -> Tuple[int, int]:
    cursor = conn.execute("INSERT INTO runs (captured_at) VALUES (?)", (captured_at,))
    run_id = int(cursor.lastrowid)
    ok_count = 0
    try:
        for username in usernames:
            info = info_results[username]
            if info["status"] != "ok":
                conn.execute(
                    SNAPSHOT_SQL,
                    (
                        run_id,
                        username,
                        "error",
                        str(info.get("code") or "error"),
                        str(info.get("message") or ""),
                        None,
                        f"https://www.tiktok.com/@{username}",
                        None,
                        None,
                        None,
                        None,
                        None,
                        None,
                    ),
                )
                continue
            ok_count += 1
            profile = normalize_profile(info["data"], username)
            video_result = video_results.get(username)
            latest: Optional[Dict[str, Any]] = None
            videos_error: Optional[str] = None
            if video_result is None:
                videos_error = (
                    f"{videos_phase_error[0]}: {videos_phase_error[1]}"
                    if videos_phase_error
                    else "videos not requested"
                )
            elif video_result["status"] == "ok":
                latest = normalize_latest_video(video_result["data"], username)
            else:
                videos_error = f"{video_result['code']}: {video_result['message']}"
            conn.execute(
                SNAPSHOT_SQL,
                (
                    run_id,
                    username,
                    "ok",
                    None,
                    None,
                    profile["followers"],
                    profile["profile_url"],
                    latest["video_id"] if latest else None,
                    latest["url"] if latest else None,
                    latest["description"] if latest else None,
                    latest["created_at"] if latest else None,
                    latest["likes"] if latest else None,
                    videos_error,
                ),
            )
        conn.execute(
            "UPDATE runs SET finished_at = ? WHERE id = ?", (iso_z(now_utc()), run_id)
        )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return run_id, ok_count


# ---------------------------------------------------------------------------
# Daily report
# ---------------------------------------------------------------------------


def build_report(conn: sqlite3.Connection, run_id: int) -> Dict[str, Any]:
    run = conn.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
    if run is None:
        raise TrackerError(f"Run #{run_id} not found.")
    snapshots = conn.execute(
        "SELECT * FROM snapshots WHERE run_id = ? ORDER BY id", (run_id,)
    ).fetchall()

    prev_run_row = conn.execute(
        "SELECT MAX(run_id) AS rid FROM snapshots WHERE run_id < ? AND status = 'ok'",
        (run_id,),
    ).fetchone()
    previous_run: Optional[Dict[str, Any]] = None
    if prev_run_row is not None and prev_run_row["rid"] is not None:
        prev_run = conn.execute(
            "SELECT id, captured_at FROM runs WHERE id = ?", (prev_run_row["rid"],)
        ).fetchone()
        if prev_run is not None:
            previous_run = {
                "run_id": prev_run["id"],
                "captured_at": prev_run["captured_at"],
            }

    profiles: List[Dict[str, Any]] = []
    for snap in snapshots:
        username = snap["username"]
        profile_url = snap["profile_url"] or f"https://www.tiktok.com/@{username}"
        entry: Dict[str, Any] = {
            "username": username,
            "status": snap["status"],
            "profile_url": profile_url,
            "followers": None,
            "follower_change": None,
            "latest_video_id": None,
            "latest_video_url": None,
            "latest_video_description": None,
            "latest_video_created_at": None,
            "latest_video_likes": None,
            "likes_gained": None,
            "new_video": False,
            "videos_error": snap["videos_error"],
            "error_code": snap["error_code"],
            "error_message": snap["error_message"],
        }
        if snap["status"] == "ok":
            prev = conn.execute(
                """
                SELECT * FROM snapshots
                 WHERE username = ? AND status = 'ok' AND run_id < ?
                 ORDER BY run_id DESC, id DESC
                 LIMIT 1
                """,
                (username, run_id),
            ).fetchone()
            follower_change = None
            if (
                prev is not None
                and snap["followers"] is not None
                and prev["followers"] is not None
            ):
                follower_change = int(snap["followers"]) - int(prev["followers"])

            likes_gained: Optional[int] = None
            new_video = False
            if (
                snap["latest_video_id"]
                and snap["latest_video_likes"] is not None
                and prev is not None
                and prev["latest_video_id"]
            ):
                if prev["latest_video_id"] == snap["latest_video_id"]:
                    if prev["latest_video_likes"] is not None:
                        likes_gained = int(snap["latest_video_likes"]) - int(
                            prev["latest_video_likes"]
                        )
                else:
                    new_video = True

            entry.update(
                {
                    "followers": snap["followers"],
                    "follower_change": follower_change,
                    "latest_video_id": snap["latest_video_id"],
                    "latest_video_url": snap["latest_video_url"],
                    "latest_video_description": snap["latest_video_description"] or "",
                    "latest_video_created_at": snap["latest_video_created_at"],
                    "latest_video_likes": snap["latest_video_likes"],
                    "likes_gained": likes_gained,
                    "new_video": new_video,
                }
            )
        profiles.append(entry)

    changes = [p["follower_change"] for p in profiles if p["follower_change"] is not None]
    followers_overall = sum(changes) if changes else None
    return {
        "run_id": run_id,
        "captured_at": run["captured_at"],
        "previous_run": previous_run,
        "profile_count": len(profiles),
        "followers_overall": followers_overall,
        "profiles": profiles,
    }


def fmt_int(value: Optional[int]) -> str:
    if value is None:
        return EMPTY
    return f"{int(value):,}"


def fmt_signed(value: Optional[int]) -> str:
    if value is None:
        return EMPTY
    number = int(value)
    if number > 0:
        return f"+{number:,}"
    if number < 0:
        return f"-{abs(number):,}"
    return "0"


def clean_inline(text: Any, limit: Optional[int] = None) -> str:
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if limit and len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "\u2026"
    return (
        cleaned.replace("\\", "\\\\")
        .replace("[", "\\[")
        .replace("]", "\\]")
        .replace("|", "\\|")
    )


def render_markdown(report: Dict[str, Any]) -> str:
    date = str(report["captured_at"])[:10]
    count = report["profile_count"]
    count_label = f"{count} profile" if count == 1 else f"{count} profiles"
    lines = [f"# TikTok Daily Report \u2014 {date}", ""]
    if report["previous_run"] is None:
        lines.append(
            f"**{count_label}** \u00b7 Baseline snapshot saved. "
            "Run the same command again tomorrow to see followers gained/lost and "
            "likes gained on each profile's latest video."
        )
    else:
        prev_date = str(report["previous_run"]["captured_at"])[:10]
        lines.append(
            f"Compared with {prev_date} \u00b7 **{count_label}** \u00b7 "
            f"followers **{fmt_signed(report['followers_overall'])}** overall"
        )
    lines.extend(
        [
            "",
            "| Profile | Followers | Gained/Lost | Last video | Likes | Likes gained |",
            "|---|---:|---:|---|---:|---:|",
        ]
    )
    failures: List[str] = []
    for profile in report["profiles"]:
        username = profile["username"]
        handle = f"[@{username}]({profile['profile_url']})"
        if profile["status"] != "ok":
            code = clean_inline(profile.get("error_code") or "error", 40)
            message = clean_inline(profile.get("error_message") or "", 120)
            lines.append(
                f"| {handle} | error ({code}) | {EMPTY} | {EMPTY} | {EMPTY} | {EMPTY} |"
            )
            detail = f"{code}: {message}" if message else code
            failures.append(f"- `@{username}` \u2014 profile lookup failed ({detail})")
            continue

        followers_cell = fmt_int(profile["followers"])
        change_cell = fmt_signed(profile["follower_change"])
        if profile["latest_video_id"] and profile["latest_video_url"]:
            label = clean_inline(profile["latest_video_description"], 44) or "Video"
            video_cell = f"[{label}]({profile['latest_video_url']})"
            likes_cell = fmt_int(profile["latest_video_likes"])
            if profile["new_video"]:
                likes_gained_cell = "new video"
            else:
                likes_gained_cell = fmt_signed(profile["likes_gained"])
        elif profile["videos_error"]:
            video_cell = "videos unavailable"
            likes_cell = EMPTY
            likes_gained_cell = EMPTY
            failures.append(
                f"- `@{username}` \u2014 videos unavailable ({clean_inline(profile['videos_error'], 160)})"
            )
        else:
            video_cell = "no videos"
            likes_cell = EMPTY
            likes_gained_cell = EMPTY
        lines.append(
            f"| {handle} | {followers_cell} | {change_cell} | {video_cell} "
            f"| {likes_cell} | {likes_gained_cell} |"
        )

    if any(p.get("new_video") for p in report["profiles"]):
        lines.extend(
            [
                "",
                "`new video` = the profile's latest video changed since the previous snapshot.",
            ]
        )
    if failures:
        lines.extend(["", "## Failures", ""])
        lines.extend(failures)
    return "\n".join(lines) + "\n"


def render_dry_run(usernames: Sequence[str], api_url: str) -> str:
    batches = math.ceil(len(usernames) / BATCH_LIMIT)
    lines = [
        "# Dry run \u2014 no API calls made",
        "",
        f"**API URL:** {api_url}",
        f"**Profiles:** {len(usernames)}",
        "",
        "## Calls behind it",
        "",
        f"1. `POST {api_url}{INFO_ENDPOINT}` \u2014 {batches} batch(es) of profile info",
        f"2. `POST {api_url}{VIDEOS_ENDPOINT}` \u2014 {batches} batch(es) of latest videos (`tab=latest`, `pages=1`)",
        "",
        "## Profiles",
        "",
    ]
    lines.extend(f"- `@{username}`" for username in usernames)
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="track.py",
        description=(
            "Track TikTok profiles with the Datapal API and report, each day, "
            "followers gained/lost per profile and likes gained on each latest video."
        ),
        epilog=(
            "Environment:\n"
            "  DATAPAL_API_KEY            Datapal API key (never written to disk or logs)\n"
            "  DATAPAL_API_URL            Override API base URL (default https://api.datapal.dev)\n"
            "  TIKTOK_TRACKER_DATA_DIR    Override data directory (default .tiktok-tracker)\n"
            "  TIKTOK_TRACKER_POLL_INTERVAL / TIKTOK_TRACKER_POLL_TIMEOUT  Batch polling controls\n\n"
            "Exit codes: 0 report generated, 1 API/network failure, 2 usage/configuration/input error."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    track_cmd = sub.add_parser(
        "track",
        help="Track profiles and print today's report",
        description=(
            "Track handles, @handles, profile URLs, or list files (one per line). "
            "Makes two batched calls: profile info and latest videos."
        ),
    )
    track_cmd.add_argument(
        "targets",
        nargs="*",
        metavar="TARGET",
        help="Handle, @handle, profile URL, path to a list file, or '-' for stdin.",
    )
    track_cmd.add_argument(
        "--data-dir",
        default=None,
        help="Directory for tracker.sqlite3 and reports/ (default: $TIKTOK_TRACKER_DATA_DIR or .tiktok-tracker).",
    )
    track_cmd.add_argument(
        "--api-url",
        default=None,
        help="Datapal API base URL (default: $DATAPAL_API_URL or https://api.datapal.dev).",
    )
    track_cmd.add_argument(
        "--dry-run",
        action="store_true",
        help="Show parsed profiles and the two batch calls without calling the API.",
    )
    return parser


def main(
    argv: Optional[Sequence[str]] = None,
    *,
    stdout: Optional[TextIO] = None,
    stderr: Optional[TextIO] = None,
    stdin: Optional[TextIO] = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    inp = stdin if stdin is not None else sys.stdin

    try:
        api_url = resolve_api_url(args.api_url)
        usernames = parse_targets(args.targets, inp)
    except (InputError, ConfigError) as exc:
        print(f"Error: {exc}", file=err)
        return 2

    if args.dry_run:
        emit(out, render_dry_run(usernames, api_url))
        return 0

    try:
        api_key = get_api_key()
    except ConfigError as exc:
        print(f"Error: {exc}", file=err)
        return 2

    data_dir = resolve_data_dir(args.data_dir)
    try:
        conn = connect_db(data_dir)
    except (OSError, sqlite3.Error) as exc:
        print(f"Error: could not open data directory {data_dir}: {exc}", file=err)
        return 2

    try:
        client = DatapalClient(api_url, api_key)
        info_results = fetch_info(client, usernames)
        info_ok = [u for u in usernames if info_results[u]["status"] == "ok"]
        video_results, videos_phase_error = fetch_videos(client, info_ok)
        run_id, ok_count = persist_run(
            conn,
            usernames,
            info_results,
            video_results,
            videos_phase_error,
            iso_z(now_utc()),
        )
        report = build_report(conn, run_id)
        text = render_markdown(report)
        report_path = data_dir / "reports" / f"run-{run_id:04d}.md"
        try:
            report_path.parent.mkdir(parents=True, exist_ok=True)
            report_path.write_text(text, encoding="utf-8")
        except OSError as exc:
            print(f"Error: could not write report to {report_path}: {exc}", file=err)
            return 2
        emit(out, text)
        if videos_phase_error is not None:
            print(
                f"Warning: videos lookup failed ({videos_phase_error[0]}: "
                f"{videos_phase_error[1]}); follower data was saved.",
                file=err,
            )
        if ok_count == 0:
            print(
                f"Error: no profiles were tracked (all {len(usernames)} lookup(s) failed).",
                file=err,
            )
        print(f"Saved report: {report_path}", file=err)
        return 0 if ok_count > 0 else 1
    except ApiError as exc:
        print(f"Error: {exc.code}: {exc.message}", file=err)
        return 1
    except TrackerError as exc:
        print(f"Error: {exc}", file=err)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(0)
