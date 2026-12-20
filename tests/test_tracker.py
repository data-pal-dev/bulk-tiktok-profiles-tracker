#!/usr/bin/env python3
"""Offline test suite for scripts/track.py (stdlib unittest only).

Uses a local fake Datapal HTTP server, so no network is needed.
Run: python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import copy
import io
import json
import os
import sqlite3
import sys
import tempfile
import threading
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import track  # noqa: E402

SECRET_KEY = "test-secret-key-123"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def iso_dt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def make_profile(
    username: str,
    *,
    followers: int = 1000,
    likes: int = 5000,
    videos: int = 10,
    nickname: str | None = None,
) -> dict:
    return {
        "userId": f"uid-{username}",
        "nickname": nickname or username.title(),
        "url": f"https://www.tiktok.com/@{username}",
        "stats": {
            "followerCount": followers,
            "followingCount": 10,
            "likeCount": likes,
            "videoCount": videos,
        },
    }


def make_video(
    username: str,
    video_id: str,
    *,
    days_ago: float = 1,
    likes: int = 100,
    comments: int = 10,
    shares: int = 5,
    play_count: int = 1000,
    description: str = "video description",
    created_at: str | None = None,
) -> dict:
    created = created_at or iso_dt(utc_now() - timedelta(days=days_ago))
    return {
        "videoId": video_id,
        "url": f"https://www.tiktok.com/@{username}/video/{video_id}",
        "description": description,
        "createdAt": created,
        "stats": {
            "playCount": play_count,
            "likeCount": likes,
            "commentCount": comments,
            "shareCount": shares,
        },
    }


class FakeState:
    def __init__(self) -> None:
        self.profiles: dict[str, dict] = {}
        self.videos: dict[str, list[dict]] = {}
        self.videos_http_error: tuple[int, str, str] | None = None
        self.expected_key = SECRET_KEY
        self.poll_once = False
        self.calls: list[dict] = []
        self.pending: dict[str, dict] = {}
        self.lock = threading.Lock()

    def calls_to(self, method: str, path: str) -> list[dict]:
        return [c for c in self.calls if c["method"] == method and c["path"] == path]


class FakeHandler(BaseHTTPRequestHandler):
    state: FakeState

    def log_message(self, fmt: str, *args: object) -> None:  # keep test output quiet
        return

    def _send(self, status: int, payload: dict) -> None:
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        token = (self.headers.get("Authorization") or "").strip()
        if token == f"Bearer {self.state.expected_key}":
            return True
        self._send(
            401,
            {
                "error": {
                    "code": "unauthorized",
                    "message": f"Invalid API key: {token}",
                }
            },
        )
        return False

    def do_GET(self) -> None:  # noqa: N802
        with self.state.lock:
            self.state.calls.append({"method": "GET", "path": self.path, "body": None})
            payload = self.state.pending.pop(self.path.rsplit("/", 1)[-1], None)
        if payload is None:
            self._send(404, {"error": {"code": "not_found", "message": "Page Not Found"}})
            return
        self._send(200, payload)

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        payload = json.loads(raw.decode("utf-8")) if raw else None
        with self.state.lock:
            self.state.calls.append(
                {
                    "method": "POST",
                    "path": self.path,
                    "body": payload,
                    "auth_ok": (self.headers.get("Authorization") or "")
                    == f"Bearer {self.state.expected_key}",
                }
            )
        if not self._authorized():
            return
        if self.path == track.INFO_ENDPOINT:
            response = self._info_response(payload or [])
        elif self.path == track.VIDEOS_ENDPOINT:
            if self.state.videos_http_error is not None:
                status, code, message = self.state.videos_http_error
                self._send(status, {"error": {"code": code, "message": message}})
                return
            response = self._videos_response(payload or [])
        else:
            self._send(404, {"error": {"code": "not_found", "message": "Page Not Found"}})
            return
        batch_id = str(uuid.uuid4())
        response["batch_id"] = batch_id
        response["endpoint"] = self.path
        if self.state.poll_once:
            response["status"] = "running"
            with self.state.lock:
                completed = copy.deepcopy(response)
                completed["status"] = "completed"
                self.state.pending[batch_id] = completed
            self._send(200, response)
            return
        self._send(200, response)

    def _info_response(self, rows: list[dict]) -> dict:
        items = []
        ok = 0
        for index, row in enumerate(rows):
            username = row.get("username")
            if username in self.state.profiles:
                ok += 1
                items.append(
                    {
                        "index": index,
                        "input": {"username": username},
                        "status": "ok",
                        "data": copy.deepcopy(self.state.profiles[username]),
                    }
                )
            else:
                items.append(
                    {
                        "index": index,
                        "input": {"username": username},
                        "status": "error",
                        "data": None,
                        "error": {"code": "not_found", "message": "Page Not Found"},
                    }
                )
        return {
            "status": "completed",
            "items": items,
            "summary": {"requested": len(rows), "ok": ok, "failed": len(rows) - ok},
        }

    def _videos_response(self, rows: list[dict]) -> dict:
        items = []
        ok = 0
        for index, row in enumerate(rows):
            username = row.get("username")
            if username in self.state.videos:
                ok += 1
                items.append(
                    {
                        "index": index,
                        "input": row,
                        "status": "ok",
                        "data": {"videos": copy.deepcopy(self.state.videos[username])},
                    }
                )
            else:
                items.append(
                    {
                        "index": index,
                        "input": row,
                        "status": "error",
                        "data": None,
                        "error": {"code": "not_found", "message": "Page Not Found"},
                    }
                )
        return {
            "status": "completed",
            "items": items,
            "summary": {"requested": len(rows), "ok": ok, "failed": len(rows) - ok},
        }


class FakeServer:
    def __init__(self, state: FakeState) -> None:
        handler = type("BoundFakeHandler", (FakeHandler,), {"state": state})
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        host, port = self.server.server_address[:2]
        self.url = f"http://{host}:{port}"

    def __enter__(self) -> "FakeServer":
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


def invoke(
    argv: list[str],
    *,
    env: dict[str, str] | None = None,
    stdin: io.StringIO | None = None,
) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    managed = {
        "DATAPAL_API_KEY",
        "DATAPAL_API_URL",
        "TIKTOK_TRACKER_DATA_DIR",
        "TIKTOK_TRACKER_POLL_INTERVAL",
        "TIKTOK_TRACKER_POLL_TIMEOUT",
    }
    with mock.patch.dict(os.environ, {}, clear=False):
        for name in managed:
            os.environ.pop(name, None)
        if env:
            os.environ.update(env)
        code = track.main(
            argv, stdout=out, stderr=err, stdin=stdin if stdin is not None else io.StringIO("")
        )
    return code, out.getvalue(), err.getvalue()


# ---------------------------------------------------------------------------
# Pure unit tests
# ---------------------------------------------------------------------------


class InputTests(unittest.TestCase):
    def test_normalize_username_variants(self) -> None:
        cases = {
            "@Khaby.Lame": "khaby.lame",
            "khaby.lame": "khaby.lame",
            "https://www.tiktok.com/@khaby.lame": "khaby.lame",
            "https://www.tiktok.com/@khaby.lame/": "khaby.lame",
            "https://www.tiktok.com/@khaby.lame?lang=en": "khaby.lame",
            "https://www.tiktok.com/@khaby.lame/video/7678009073421405471": "khaby.lame",
            "tiktok.com/@khaby.lame": "khaby.lame",
            '"@MrBeast"': "mrbeast",
        }
        for raw, expected in cases.items():
            with self.subTest(raw=raw):
                self.assertEqual(track.normalize_username(raw), expected)

    def test_normalize_username_rejects_bad_input(self) -> None:
        bad = [
            "",
            "@",
            "bad handle",
            "bad@handle",
            "https://example.com/@foo",
            "https://vm.tiktok.com/ZMabc/",
            "https://www.tiktok.com/",
            "https://www.tiktok.com/t/ZTabc/",
            "@handle/",
            "user/extra",
        ]
        for raw in bad:
            with self.subTest(raw=raw):
                with self.assertRaises(track.InputError):
                    track.normalize_username(raw)

    def test_parse_targets_accepts_dedupes_and_at_handles_that_look_like_files(self) -> None:
        targets = track.parse_targets(
            [
                "@Alpha, beta; https://www.tiktok.com/@ALPHA/video/1",
                "@User.TXT",
                "@name.md",
                "https://www.tiktok.com/@Gamma",
            ]
        )
        self.assertEqual(targets, ["alpha", "beta", "user.txt", "name.md", "gamma"])

    def test_parse_targets_reads_list_file_and_stdin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            list_path = Path(tmp) / "profiles.txt"
            list_path.write_text(
                "\n".join(
                    [
                        "# comment line",
                        "@khaby.lame",
                        "1. charlidamelio  # inline comment",
                        "- https://www.tiktok.com/@MrBeast/video/123",
                        "* @KHABY.LAME",
                        "",
                        "2) user.txt",
                    ]
                ),
                encoding="utf-8",
            )
            targets = track.parse_targets([str(list_path), "@natgeo"])
            self.assertEqual(
                targets, ["khaby.lame", "charlidamelio", "mrbeast", "user.txt", "natgeo"]
            )
        stdin_targets = track.parse_targets(["-"], io.StringIO("@a\nb\n@A\n# skip\n"))
        self.assertEqual(stdin_targets, ["a", "b"])

    def test_parse_targets_reports_invalid_inputs_and_missing_files(self) -> None:
        with self.assertRaises(track.InputError) as ctx:
            track.parse_targets(["@good", "bad@handle", "https://vm.tiktok.com/ZMabc/"])
        message = str(ctx.exception)
        self.assertIn("bad@handle", message)
        self.assertIn("short share links", message)

        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(track.InputError) as ctx:
                track.parse_targets([str(Path(tmp) / "nope.txt")])
            self.assertIn("list file not found", str(ctx.exception))
            with self.assertRaises(track.InputError) as ctx:
                track.parse_targets([tmp])
            self.assertIn("directory", str(ctx.exception))
        with self.assertRaises(track.InputError) as ctx:
            track.parse_targets([])
        self.assertIn("No TikTok profiles provided", str(ctx.exception))
        with self.assertRaises(track.InputError) as ctx:
            track.parse_targets(["@handle/"])
        self.assertIn("not a valid TikTok username", str(ctx.exception))
        self.assertNotIn("list file not found", str(ctx.exception))

    def test_api_url_resolution(self) -> None:
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(track.resolve_api_url(None), track.DEFAULT_API_URL)
            with self.assertRaises(track.ConfigError):
                track.resolve_api_url("")
            with self.assertRaises(track.ConfigError):
                track.resolve_api_url("   ")
            with self.assertRaises(track.ConfigError):
                track.resolve_api_url("ftp://example.test")
        code, _, err = invoke(["track", "a", "--dry-run", "--api-url", ""])
        self.assertEqual(code, 2)
        self.assertIn("API URL must not be empty", err)
        code, _, err = invoke(["track", "a", "--dry-run"], env={"DATAPAL_API_URL": "  "})
        self.assertEqual(code, 2)
        self.assertIn("API URL must not be empty", err)
        code, out, err = invoke(
            ["track", "a", "--dry-run"], env={"DATAPAL_API_URL": "https://example.test/api/"}
        )
        self.assertEqual(code, 0, err)
        self.assertIn("https://example.test/api", out)

    def test_dry_run_lists_profiles_and_two_calls_without_key_or_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "data"
            handles = [f"user{i}" for i in range(15)]
            code, out, err = invoke(
                ["track", *handles, "--dry-run", "--data-dir", str(data_dir)]
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(err, "")
            self.assertIn("15", out)
            self.assertEqual(out.count("POST https://api.datapal.dev/v1/tiktok/profiles/"), 2)
            self.assertIn("/v1/tiktok/profiles/info", out)
            self.assertIn("/v1/tiktok/profiles/videos", out)
            self.assertIn("`@user14`", out)
            self.assertFalse(data_dir.exists())


class ParsingAndFormattingTests(unittest.TestCase):
    def test_to_int_accepts_numbers_and_compact_strings(self) -> None:
        self.assertEqual(track.to_int(12), 12)
        self.assertEqual(track.to_int("12"), 12)
        self.assertEqual(track.to_int("2.1M"), 2_100_000)
        self.assertEqual(track.to_int("15.5K"), 15_500)
        self.assertEqual(track.to_int(None), 0)
        self.assertEqual(track.to_int("n/a"), 0)

    def test_parse_iso_handles_z_and_offsets(self) -> None:
        self.assertIsNotNone(track.parse_iso("2026-12-20T15:00:00Z"))
        self.assertIsNotNone(track.parse_iso("2026-12-20T16:00:00+01:00"))
        self.assertIsNone(track.parse_iso("not a date"))
        self.assertIsNone(track.parse_iso(None))

    def test_normalize_latest_video_picks_newest_created_at(self) -> None:
        older = make_video("alpha", "old", days_ago=10, likes=300, description="old")
        newer = make_video("alpha", "new", days_ago=1, likes=500, description="new")
        latest = track.normalize_latest_video({"videos": [older, newer]}, "alpha")
        self.assertIsNotNone(latest)
        self.assertEqual(latest["video_id"], "new")
        self.assertEqual(latest["likes"], 500)
        self.assertEqual(latest["description"], "new")
        self.assertEqual(latest["url"], "https://www.tiktok.com/@alpha/video/new")

        # Ties on createdAt go to the first item in the feed.
        tie_a = make_video("alpha", "tie_a", created_at="2026-12-19T12:00:00Z", likes=10)
        tie_b = make_video("alpha", "tie_b", created_at="2026-12-19T12:00:00Z", likes=20)
        latest_tie = track.normalize_latest_video({"videos": [tie_a, tie_b]}, "alpha")
        self.assertEqual(latest_tie["video_id"], "tie_a")

        # videoId missing: recover from URL; empty list returns None.
        no_id = make_video("alpha", "12345", days_ago=2)
        no_id.pop("videoId")
        recovered = track.normalize_latest_video({"videos": [no_id]}, "alpha")
        self.assertEqual(recovered["video_id"], "12345")
        self.assertIsNone(track.normalize_latest_video({"videos": []}, "alpha"))
        self.assertIsNone(track.normalize_latest_video({}, "alpha"))

    def test_number_and_signed_formatting(self) -> None:
        self.assertEqual(track.fmt_int(None), "\u2014")
        self.assertEqual(track.fmt_int(162899983), "162,899,983")
        self.assertEqual(track.fmt_signed(None), "\u2014")
        self.assertEqual(track.fmt_signed(0), "0")
        self.assertEqual(track.fmt_signed(154), "+154")
        self.assertEqual(track.fmt_signed(-17), "-17")
        self.assertEqual(track.fmt_signed(-1234), "-1,234")


# ---------------------------------------------------------------------------
# End-to-end tests against the fake Datapal server
# ---------------------------------------------------------------------------


class TrackerEndToEndTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = Path(self.tmp.name) / "data"

    def make_state(self) -> FakeState:
        state = FakeState()
        state.profiles["alpha"] = make_profile("alpha", followers=10000, likes=50000, videos=10)
        state.profiles["beta"] = make_profile("beta", followers=20000, likes=80000, videos=20)
        state.videos["alpha"] = [
            make_video("alpha", "a_old", days_ago=10, likes=300, description="old alpha clip"),
            make_video("alpha", "a_new", days_ago=1, likes=500, description="new alpha clip"),
        ]
        state.videos["beta"] = [
            make_video("beta", "b1", days_ago=2, likes=50, description="beta clip"),
        ]
        return state

    def env(self, server: FakeServer, **extra: str) -> dict[str, str]:
        values = {"DATAPAL_API_KEY": SECRET_KEY, "DATAPAL_API_URL": server.url}
        values.update(extra)
        return values

    def test_baseline_run_makes_two_batch_calls_and_saves_snapshot(self) -> None:
        state = self.make_state()
        with FakeServer(state) as server:
            code, out, err = invoke(
                ["track", "@Alpha", "https://www.tiktok.com/@beta/video/999", "--data-dir", str(self.data_dir)],
                env=self.env(server),
            )
            self.assertEqual(code, 0, err)

            # Exactly two batch calls: one info, one videos.
            posts = [c for c in state.calls if c["method"] == "POST"]
            info_calls = state.calls_to("POST", "/v1/tiktok/profiles/info")
            video_calls = state.calls_to("POST", "/v1/tiktok/profiles/videos")
            self.assertEqual(len(posts), 2)
            self.assertEqual(len(info_calls), 1)
            self.assertEqual(len(video_calls), 1)
            self.assertEqual(info_calls[0]["body"], [{"username": "alpha"}, {"username": "beta"}])
            self.assertEqual(
                video_calls[0]["body"],
                [
                    {"username": "alpha", "tab": "latest", "pages": 1},
                    {"username": "beta", "tab": "latest", "pages": 1},
                ],
            )

            self.assertIn("# TikTok Daily Report \u2014", out)
            self.assertIn("Baseline snapshot saved", out)
            self.assertIn(
                "| [@alpha](https://www.tiktok.com/@alpha) | 10,000 | \u2014 "
                "| [new alpha clip](https://www.tiktok.com/@alpha/video/a_new) | 500 | \u2014 |",
                out,
            )
            self.assertIn(
                "| [@beta](https://www.tiktok.com/@beta) | 20,000 | \u2014 "
                "| [beta clip](https://www.tiktok.com/@beta/video/b1) | 50 | \u2014 |",
                out,
            )
            self.assertIn("Saved report:", err)

            report_path = self.data_dir / "reports" / "run-0001.md"
            self.assertTrue(report_path.is_file())
            self.assertEqual(report_path.read_text(encoding="utf-8"), out)

            conn = sqlite3.connect(str(self.data_dir / "tracker.sqlite3"))
            conn.row_factory = sqlite3.Row
            try:
                runs = conn.execute("SELECT * FROM runs").fetchall()
                self.assertEqual(len(runs), 1)
                self.assertIsNotNone(runs[0]["finished_at"])
                snap = conn.execute("SELECT * FROM snapshots WHERE username='alpha'").fetchone()
                self.assertEqual(snap["status"], "ok")
                self.assertEqual(snap["followers"], 10000)
                self.assertEqual(snap["latest_video_id"], "a_new")
                self.assertEqual(snap["latest_video_likes"], 500)
                self.assertEqual(snap["latest_video_description"], "new alpha clip")
                self.assertIsNone(snap["videos_error"])
            finally:
                conn.close()

            # The API key must not leak anywhere.
            self.assertNotIn(SECRET_KEY, out)
            self.assertNotIn(SECRET_KEY, err)
            self.assertNotIn(SECRET_KEY, report_path.read_text(encoding="utf-8"))
            self.assertNotIn(SECRET_KEY.encode(), (self.data_dir / "tracker.sqlite3").read_bytes())

    def test_next_days_report_follower_gains_losses_and_likes_gained(self) -> None:
        state = self.make_state()
        with FakeServer(state) as server:
            env = self.env(server)
            code, out, err = invoke(
                ["track", "alpha", "beta", "--data-dir", str(self.data_dir)], env=env
            )
            self.assertEqual(code, 0, err)
            first_date = out.splitlines()[0].rsplit("\u2014 ", 1)[-1]

            # Day 2: alpha gains followers and likes on the same latest video;
            # beta loses followers and its latest video's likes are unchanged.
            state.profiles["alpha"]["stats"]["followerCount"] = 10125
            state.videos["alpha"][1]["stats"]["likeCount"] = 720
            state.profiles["beta"]["stats"]["followerCount"] = 19940
            code, out, err = invoke(
                ["track", "alpha", "beta", "--data-dir", str(self.data_dir)], env=env
            )
            self.assertEqual(code, 0, err)
            self.assertIn(f"Compared with {first_date}", out)
            self.assertIn("followers **+65** overall", out)
            self.assertIn(
                "| [@alpha](https://www.tiktok.com/@alpha) | 10,125 | +125 "
                "| [new alpha clip](https://www.tiktok.com/@alpha/video/a_new) | 720 | +220 |",
                out,
            )
            self.assertIn(
                "| [@beta](https://www.tiktok.com/@beta) | 19,940 | -60 "
                "| [beta clip](https://www.tiktok.com/@beta/video/b1) | 50 | 0 |",
                out,
            )
            self.assertTrue((self.data_dir / "reports" / "run-0002.md").is_file())

            # Day 3: alpha posts a new latest video; beta's same video gains likes.
            state.videos["alpha"].append(
                make_video("alpha", "a_newest", days_ago=0.1, likes=12, description="brand new")
            )
            state.profiles["alpha"]["stats"]["followerCount"] = 10125
            state.videos["beta"][0]["stats"]["likeCount"] = 80
            code, out, err = invoke(
                ["track", "alpha", "beta", "--data-dir", str(self.data_dir)], env=env
            )
            self.assertEqual(code, 0, err)
            self.assertIn(
                "| [@alpha](https://www.tiktok.com/@alpha) | 10,125 | 0 "
                "| [brand new](https://www.tiktok.com/@alpha/video/a_newest) | 12 | new video |",
                out,
            )
            self.assertIn(
                "| [@beta](https://www.tiktok.com/@beta) | 19,940 | 0 "
                "| [beta clip](https://www.tiktok.com/@beta/video/b1) | 80 | +30 |",
                out,
            )
            self.assertIn("`new video` = the profile's latest video changed", out)
            self.assertTrue((self.data_dir / "reports" / "run-0003.md").is_file())

    def test_not_found_profile_is_reported_and_others_still_tracked(self) -> None:
        state = self.make_state()
        with FakeServer(state) as server:
            code, out, err = invoke(
                ["track", "alpha", "missing_user", "--data-dir", str(self.data_dir)],
                env=self.env(server),
            )
            self.assertEqual(code, 0, err)
            self.assertIn(
                "| [@missing_user](https://www.tiktok.com/@missing_user) | error (not_found) "
                "| \u2014 | \u2014 | \u2014 | \u2014 |",
                out,
            )
            self.assertIn("## Failures", out)
            self.assertIn("`@missing_user`", out)
            # Videos are only requested for profiles whose info lookup succeeded.
            video_body = state.calls_to("POST", "/v1/tiktok/profiles/videos")[0]["body"]
            self.assertEqual([row["username"] for row in video_body], ["alpha"])

            # All lookups failed -> exit 1, but the report is still printed and saved.
            fresh_dir = Path(self.tmp.name) / "all-missing"
            code, out, err = invoke(
                ["track", "missing_only", "--data-dir", str(fresh_dir)],
                env=self.env(server),
            )
            self.assertEqual(code, 1)
            self.assertIn("error (not_found)", out)
            self.assertIn("no profiles were tracked", err)
            self.assertTrue((fresh_dir / "reports" / "run-0001.md").is_file())

    def test_videos_failure_keeps_follower_tracking_and_next_run_recovers(self) -> None:
        state = self.make_state()
        state.videos_http_error = (404, "not_found", "Page Not Found")
        with FakeServer(state) as server:
            env = self.env(server)
            code, out, err = invoke(
                ["track", "alpha", "--data-dir", str(self.data_dir)], env=env
            )
            self.assertEqual(code, 0, err)
            self.assertIn("videos unavailable", out)
            self.assertIn(
                "| [@alpha](https://www.tiktok.com/@alpha) | 10,000 | \u2014 "
                "| videos unavailable | \u2014 | \u2014 |",
                out,
            )
            self.assertIn("Warning: videos lookup failed", err)

            # Next run: videos work again. Followers compare with the previous
            # snapshot, but likes gained stays blank because there was no prior video.
            state.videos_http_error = None
            state.profiles["alpha"]["stats"]["followerCount"] = 10100
            state.videos["alpha"][1]["stats"]["likeCount"] = 700
            code, out, err = invoke(
                ["track", "alpha", "--data-dir", str(self.data_dir)], env=env
            )
            self.assertEqual(code, 0, err)
            self.assertIn(
                "| [@alpha](https://www.tiktok.com/@alpha) | 10,100 | +100 "
                "| [new alpha clip](https://www.tiktok.com/@alpha/video/a_new) | 700 | \u2014 |",
                out,
            )

    def test_polling_uses_get_without_reposting(self) -> None:
        state = self.make_state()
        state.poll_once = True
        with FakeServer(state) as server:
            code, out, err = invoke(
                ["track", "alpha", "--data-dir", str(self.data_dir)],
                env=self.env(server, TIKTOK_TRACKER_POLL_INTERVAL="0"),
            )
            self.assertEqual(code, 0, err)
            self.assertEqual(len(state.calls_to("POST", "/v1/tiktok/profiles/info")), 1)
            self.assertEqual(len(state.calls_to("POST", "/v1/tiktok/profiles/videos")), 1)
            gets = [c for c in state.calls if c["method"] == "GET"]
            self.assertEqual(len(gets), 2)
            self.assertTrue(all(c["path"].startswith("/v1/batches/") for c in gets))
            self.assertIn("| [@alpha](https://www.tiktok.com/@alpha) | 10,000 |", out)

    def test_unauthorized_scrubs_key_and_makes_no_report(self) -> None:
        state = self.make_state()
        state.expected_key = "server-side-different-key"
        leaking_key = "my-very-secret-key-xyz"
        with FakeServer(state) as server:
            code, out, err = invoke(
                ["track", "alpha", "--data-dir", str(self.data_dir)],
                env={"DATAPAL_API_KEY": leaking_key, "DATAPAL_API_URL": server.url},
            )
            self.assertEqual(code, 1)
            self.assertEqual(out, "")
            self.assertIn("unauthorized", err)
            self.assertNotIn(leaking_key, err)
            self.assertNotIn(leaking_key, out)
            self.assertEqual(state.calls_to("POST", "/v1/tiktok/profiles/info")[0]["auth_ok"], False)
            self.assertEqual(state.calls_to("POST", "/v1/tiktok/profiles/videos"), [])
            conn = sqlite3.connect(str(self.data_dir / "tracker.sqlite3"))
            try:
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 0)
            finally:
                conn.close()

    def test_missing_key_and_invalid_input_make_no_api_calls(self) -> None:
        state = self.make_state()
        with FakeServer(state) as server:
            code, out, err = invoke(
                ["track", "alpha", "--data-dir", str(self.data_dir)],
                env={"DATAPAL_API_URL": server.url},
            )
            self.assertEqual(code, 2)
            self.assertIn("DATAPAL_API_KEY is not set", err)
            self.assertEqual(out, "")
            self.assertFalse(self.data_dir.exists())

            code, _, err = invoke(
                ["track", "alpha", "--dry-run", "--data-dir", str(self.data_dir)],
                env={"DATAPAL_API_URL": server.url},
            )
            self.assertEqual(code, 0, err)
            self.assertFalse(self.data_dir.exists())

            code, _, err = invoke(
                ["track", "bad@handle", "--data-dir", str(self.data_dir)],
                env=self.env(server),
            )
            self.assertEqual(code, 2)
            self.assertIn("Invalid profile input", err)
            self.assertEqual(state.calls, [])
            self.assertFalse(self.data_dir.exists())


if __name__ == "__main__":
    unittest.main()
