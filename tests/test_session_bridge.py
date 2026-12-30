from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BRIDGE_SCRIPT = ROOT_DIR / "bridge" / "session_bridge.py"
sys.path.insert(0, str(ROOT_DIR / "bridge"))

import session_bridge as sb


def _write_jsonl(path: Path, entries: list[dict], trailing_raw: str = "") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for entry in entries:
            f.write(json.dumps(entry) + "\n")
        if trailing_raw:
            f.write(trailing_raw)
    return path


def _session_meta(
    session_id: str,
    cwd: str = "/Users/example/projects/alpha",
    originator: str = "Codex Desktop",
    source: object = "vscode",
    thread_source: str = "user",
    timestamp: str = "2026-06-01T10:00:00.000Z",
    **extra: object,
) -> dict:
    payload: dict = {
        "id": session_id,
        "cwd": cwd,
        "originator": originator,
        "source": source,
        "thread_source": thread_source,
        "timestamp": timestamp,
    }
    payload.update(extra)
    return {"type": "session_meta", "timestamp": timestamp, "payload": payload}


def _turn_context(
    cwd: str = "/Users/example/projects/alpha",
    model: str = "gpt-test-1",
    timestamp: str = "2026-06-01T10:00:00.100Z",
) -> dict:
    return {
        "type": "turn_context",
        "timestamp": timestamp,
        "payload": {"cwd": cwd, "model": model},
    }


def _resp_msg(
    role: str,
    text: str,
    timestamp: str,
    msg_id: str | None = None,
    phase: str | None = None,
    extra_content: list[dict] | None = None,
) -> dict:
    ctype = "output_text" if role == "assistant" else "input_text"
    content: list[dict] = [{"type": ctype, "text": text}]
    if extra_content:
        content.extend(extra_content)
    payload: dict = {"type": "message", "role": role, "content": content}
    if msg_id:
        payload["id"] = msg_id
    if phase:
        payload["phase"] = phase
    return {"type": "response_item", "timestamp": timestamp, "payload": payload}


def _ev_user_item(text: str, timestamp: str, item_id: str = "u-1") -> dict:
    return {
        "type": "event_msg",
        "timestamp": timestamp,
        "payload": {
            "type": "item_completed",
            "item": {
                "type": "UserMessage",
                "id": item_id,
                "content": [{"type": "text", "text": text}],
            },
        },
    }


def _ev_agent_item(
    text: str,
    timestamp: str,
    item_id: str = "a-1",
    phase: str = "final_answer",
    delivery: str | None = None,
    questions: list[dict] | None = None,
) -> dict:
    item: dict = {
        "type": "AgentMessage",
        "id": item_id,
        "phase": phase,
        "content": [{"type": "Text", "text": text}] if text else [],
    }
    if delivery:
        item["delivery"] = delivery
    if questions:
        item["questions"] = questions
    return {
        "type": "event_msg",
        "timestamp": timestamp,
        "payload": {"type": "item_completed", "item": item},
    }


def _create_state_db(path: Path, threads: list[dict], edges: list[tuple[str, str]] | None = None) -> Path:
    conn = sqlite3.connect(str(path))
    cur = conn.cursor()
    cur.execute(
        """
        CREATE TABLE threads (
            id TEXT PRIMARY KEY,
            rollout_path TEXT,
            created_at INTEGER,
            updated_at INTEGER,
            created_at_ms INTEGER,
            updated_at_ms INTEGER,
            source TEXT,
            originator TEXT,
            thread_source TEXT,
            cwd TEXT,
            title TEXT,
            name TEXT,
            archived INTEGER,
            is_pinned INTEGER,
            model TEXT,
            agent_role TEXT,
            agent_nickname TEXT,
            attached_thread_parent_id TEXT
        )
        """
    )
    cols = [
        "id",
        "rollout_path",
        "created_at",
        "updated_at",
        "created_at_ms",
        "updated_at_ms",
        "source",
        "originator",
        "thread_source",
        "cwd",
        "title",
        "name",
        "archived",
        "is_pinned",
        "model",
        "agent_role",
        "agent_nickname",
        "attached_thread_parent_id",
    ]
    placeholders = ", ".join("?" for _ in cols)
    col_sql = ", ".join(cols)
    for row in threads:
        vals = [row.get(c) for c in cols]
        cur.execute(f"INSERT INTO threads ({col_sql}) VALUES ({placeholders})", vals)

    if edges:
        cur.execute(
            """
            CREATE TABLE thread_spawn_edges (
                parent_thread_id TEXT,
                child_thread_id TEXT,
                status TEXT
            )
            """
        )
        for parent_id, child_id in edges:
            cur.execute(
                "INSERT INTO thread_spawn_edges (parent_thread_id, child_thread_id, status) VALUES (?, ?, 'done')",
                (parent_id, child_id),
            )
    conn.commit()
    conn.close()
    return path


def _snapshot_tree(root: Path) -> dict[str, tuple[int, int, str]]:
    snap: dict[str, tuple[int, int, str]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            st = p.stat()
            digest = hashlib.sha256(p.read_bytes()).hexdigest()
            snap[str(p.relative_to(root))] = (st.st_size, st.st_mtime_ns, digest)
    return snap


class BaseCodexTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmpdir.name)
        self.codex_home = self.tmp / "codex_home"
        self.codex_home.mkdir(parents=True, exist_ok=True)
        self.cache_path = self.tmp / "cache" / "index_cache_v1.json"

        self._orig_codex_home = os.environ.get("CODEX_HOME")
        self._orig_cache_path = os.environ.get("CODISTILL_CACHE_PATH")
        os.environ["CODEX_HOME"] = str(self.codex_home)
        os.environ["CODISTILL_CACHE_PATH"] = str(self.cache_path)

    def tearDown(self) -> None:
        if self._orig_codex_home is None:
            os.environ.pop("CODEX_HOME", None)
        else:
            os.environ["CODEX_HOME"] = self._orig_codex_home
        if self._orig_cache_path is None:
            os.environ.pop("CODISTILL_CACHE_PATH", None)
        else:
            os.environ["CODISTILL_CACHE_PATH"] = self._orig_cache_path
        self._tmpdir.cleanup()


class TestDiscoveryAndEnrichment(BaseCodexTestCase):
    def test_active_archived_sources_kinds_titles_and_disambiguation(self) -> None:
        s_main = self.codex_home / "sessions/2026/06/01/rollout-2026-06-01-11111111-1111-1111-1111-111111111111.jsonl"
        _write_jsonl(
            s_main,
            [
                _session_meta(
                    "11111111-1111-1111-1111-111111111111",
                    cwd="/Users/example/team-a/webapp",
                    originator="Codex Desktop",
                    source="vscode",
                    thread_source="user",
                ),
                _turn_context(cwd="/Users/example/team-a/webapp", model="gpt-6-test"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:00.200Z", "payload": {"type": "task_started"}},
                _resp_msg("developer", "System instructions", "2026-06-01T10:00:00.210Z"),
                _resp_msg("user", "# AGENTS.md instructions for /repo\n...", "2026-06-01T10:00:00.220Z"),
                _resp_msg("user", "Build the landing page", "2026-06-01T10:00:01.000Z"),
                _ev_user_item("Build the landing page", "2026-06-01T10:00:01.001Z", "u-1"),
                _ev_agent_item("On it.", "2026-06-01T10:00:05.000Z", "a-1", phase="final_answer"),
                _resp_msg("assistant", "On it.", "2026-06-01T10:00:05.002Z", msg_id="a-1", phase="final_answer"),
            ],
        )

        s_cli = self.codex_home / "archived_sessions/rollout-2026-06-01-22222222-2222-2222-2222-222222222222.jsonl"
        _write_jsonl(
            s_cli,
            [
                _session_meta(
                    "22222222-2222-2222-2222-222222222222",
                    cwd="/Users/example/team-b/webapp",
                    originator="codex-tui",
                    source="cli",
                    thread_source="user",
                ),
                _resp_msg("user", "Fix build script", "2026-06-01T09:00:01.000Z"),
                _ev_user_item("Fix build script", "2026-06-01T09:00:01.001Z", "u-2"),
                _ev_agent_item("Fixed.", "2026-06-01T09:00:03.000Z", "a-2"),
            ],
        )

        s_ide = self.codex_home / "sessions/2026/06/02/rollout-33333333-3333-3333-3333-333333333333.jsonl"
        _write_jsonl(
            s_ide,
            [
                _session_meta(
                    "33333333-3333-3333-3333-333333333333",
                    cwd="/tmp/scratch-run",
                    originator="codex_vscode",
                    source="vscode",
                ),
                _ev_user_item("Quick scratch test", "2026-06-02T10:00:00.000Z", "u-3"),
                _ev_agent_item("Done.", "2026-06-02T10:00:01.000Z", "a-3"),
            ],
        )

        s_unk = self.codex_home / "sessions/2026/06/02/rollout-44444444-4444-4444-4444-444444444444.jsonl"
        _write_jsonl(
            s_unk,
            [
                _session_meta(
                    "44444444-4444-4444-4444-444444444444",
                    cwd="",
                    originator="mystery_client",
                    source="custom_runner",
                ),
                _ev_user_item("Hello from unknown", "2026-06-02T11:00:00.000Z", "u-4"),
                _ev_agent_item("Hi.", "2026-06-02T11:00:01.000Z", "a-4"),
            ],
        )

        s_sub = self.codex_home / "sessions/2026/06/02/rollout-55555555-5555-5555-5555-555555555555.jsonl"
        _write_jsonl(
            s_sub,
            [
                _session_meta(
                    "55555555-5555-5555-5555-555555555555",
                    cwd="/Users/example/team-a/webapp",
                    originator="",
                    source={
                        "subagent": {
                            "thread_spawn": {
                                "parent_thread_id": "11111111-1111-1111-1111-111111111111",
                                "depth": 1,
                                "agent_path": "/root/helper",
                                "agent_nickname": "Scout",
                                "agent_role": None,
                            }
                        }
                    },
                    thread_source="subagent",
                    parent_thread_id="11111111-1111-1111-1111-111111111111",
                    agent_nickname="Scout",
                ),
                _ev_agent_item("Subagent report ready.", "2026-06-02T12:00:00.000Z", "a-5"),
            ],
        )

        s_guard = self.codex_home / "sessions/2026/06/02/rollout-66666666-6666-6666-6666-666666666666.jsonl"
        _write_jsonl(
            s_guard,
            [
                _session_meta(
                    "66666666-6666-6666-6666-666666666666",
                    cwd="/Users/example/team-a/webapp",
                    originator="Codex Desktop",
                    source={"subagent": {"other": "guardian"}},
                    thread_source="guardian_review",
                    parent_thread_id="99999999-9999-9999-9999-999999999999",
                ),
                _ev_user_item("Review command", "2026-06-02T13:00:00.000Z", "u-6"),
                _ev_agent_item("Approved.", "2026-06-02T13:00:01.000Z", "a-6"),
            ],
        )

        s_fork = self.codex_home / "sessions/2026/06/02/rollout-77777777-7777-7777-7777-777777777777.jsonl"
        _write_jsonl(
            s_fork,
            [
                _session_meta(
                    "77777777-7777-7777-7777-777777777777",
                    cwd="/Users/example/team-a/webapp",
                    originator="Codex Desktop",
                    source="vscode",
                    thread_source="user",
                    forked_from_id="11111111-1111-1111-1111-111111111111",
                    attached_thread=True,
                ),
                _resp_msg("user", "Replayed parent context should be skipped", "2026-06-02T13:59:00.000Z"),
                {"type": "event_msg", "timestamp": "2026-06-02T14:00:00.000Z", "payload": {"type": "task_started"}},
                _resp_msg("user", "Fork follow-up", "2026-06-02T14:00:01.000Z"),
                _ev_user_item("Fork follow-up", "2026-06-02T14:00:01.001Z", "u-7"),
                _ev_agent_item("Fork answer.", "2026-06-02T14:00:02.000Z", "a-7"),
            ],
        )

        s_empty = self.codex_home / "sessions/2026/06/02/rollout-88888888-8888-8888-8888-888888888888.jsonl"
        _write_jsonl(s_empty, [_session_meta("88888888-8888-8888-8888-888888888888")])

        _write_jsonl(
            self.codex_home / "session_index.jsonl",
            [
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "thread_name": "Landing Page Build",
                    "updated_at": "2026-06-01T10:05:00.000Z",
                },
                {
                    "id": "99999999-9999-9999-9999-999999999999",
                    "thread_name": "Pruned Parent Thread",
                    "updated_at": "2026-05-01T10:00:00.000Z",
                },
            ],
        )

        _create_state_db(
            self.codex_home / "state_5.sqlite",
            threads=[
                {
                    "id": "11111111-1111-1111-1111-111111111111",
                    "name": "SQLite Name Lower Priority",
                    "title": "Long prompt title",
                    "is_pinned": 1,
                    "archived": 0,
                    "model": "gpt-6-sqlite",
                },
                {
                    "id": "22222222-2222-2222-2222-222222222222",
                    "name": "Archived CLI Fix",
                    "is_pinned": 0,
                    "archived": 1,
                    "model": "gpt-6-cli",
                },
            ],
            edges=[("11111111-1111-1111-1111-111111111111", "55555555-5555-5555-5555-555555555555")],
        )

        res = sb.discover_sessions()
        self.assertEqual(res["count"], 7)
        by_id = {s["id"]: s for s in res["sessions"]}
        self.assertNotIn("88888888-8888-8888-8888-888888888888", by_id)

        m = by_id["11111111-1111-1111-1111-111111111111"]
        self.assertEqual(m["source"], "app")
        self.assertEqual(m["sessionKind"], "main")
        self.assertFalse(m["isSideSession"])
        self.assertEqual(m["title"], "Landing Page Build")
        self.assertTrue(m["isStarred"])
        self.assertFalse(m["isArchived"])
        self.assertEqual(m["model"], "gpt-6-test")
        self.assertEqual(m["projectName"], "team-a/webapp")

        c = by_id["22222222-2222-2222-2222-222222222222"]
        self.assertEqual(c["source"], "cli")
        self.assertTrue(c["isArchived"])
        self.assertEqual(c["title"], "Archived CLI Fix")
        self.assertEqual(c["model"], "gpt-6-cli")
        self.assertEqual(c["projectName"], "team-b/webapp")

        ide = by_id["33333333-3333-3333-3333-333333333333"]
        self.assertEqual(ide["source"], "ide")
        self.assertTrue(ide["isScratch"])
        self.assertEqual(ide["projectName"], sb.SCRATCH_NAME)

        unk = by_id["44444444-4444-4444-4444-444444444444"]
        self.assertEqual(unk["source"], "unknown")
        self.assertTrue(unk["isScratch"])

        sub = by_id["55555555-5555-5555-5555-555555555555"]
        self.assertEqual(sub["sessionKind"], "subagent")
        self.assertTrue(sub["isSideSession"])
        self.assertEqual(sub["parentSessionId"], "11111111-1111-1111-1111-111111111111")
        self.assertEqual(sub["parentTitle"], "Landing Page Build")
        self.assertEqual(sub["source"], "app")
        self.assertEqual(sub["title"], "Subagent: Scout")

        guard = by_id["66666666-6666-6666-6666-666666666666"]
        self.assertEqual(guard["sessionKind"], "subagent")
        self.assertTrue(guard["isSideSession"])
        self.assertEqual(guard["parentTitle"], "Pruned Parent Thread")

        fork = by_id["77777777-7777-7777-7777-777777777777"]
        self.assertEqual(fork["sessionKind"], "fork")
        self.assertTrue(fork["isSideSession"])
        self.assertEqual(fork["parentTitle"], "Landing Page Build")
        self.assertEqual(fork["userCount"], 1)
        self.assertEqual(fork["assistantCount"], 1)

    def test_missing_and_corrupt_sqlite_fallback(self) -> None:
        s_path = self.codex_home / "sessions/2026/06/03/rollout-aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa.jsonl"
        _write_jsonl(
            s_path,
            [
                _session_meta("aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa", originator="Codex Desktop"),
                _ev_user_item("Works without DB", "2026-06-03T10:00:00.000Z", "u-1"),
                _ev_agent_item("Yes.", "2026-06-03T10:00:01.000Z", "a-1"),
            ],
        )

        res_missing = sb.discover_sessions()
        self.assertEqual(res_missing["count"], 1)
        self.assertEqual(res_missing["sessions"][0]["source"], "app")

        (self.codex_home / "state_5.sqlite").write_bytes(b"NOT A REAL SQLITE DATABASE!!!")
        res_corrupt = sb.discover_sessions()
        self.assertEqual(res_corrupt["count"], 1)
        self.assertEqual(res_corrupt["sessions"][0]["title"], "Works without DB")


class TestMidRunAndStreamingInvariants(BaseCodexTestCase):
    def test_modern_item_completed_mid_run_order_dups_async_and_sysrem(self) -> None:
        sysrem_text = "<system-reminder>\nNote.\n</system-reminder>\nKeep going please."
        jsonl = _write_jsonl(
            self.tmp / "modern.jsonl",
            [
                _session_meta("modern-1", cwd="/Users/example/demo"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:00.000Z", "payload": {"type": "task_started"}},
                _resp_msg("developer", "Hidden developer prompt", "2026-06-01T10:00:00.010Z"),
                _resp_msg("user", "# AGENTS.md instructions for /Users/example/demo", "2026-06-01T10:00:00.020Z"),
                _resp_msg("user", "<environment_context><cwd>/Users/example/demo</cwd></environment_context>", "2026-06-01T10:00:00.030Z"),
                _resp_msg("user", "Run tests", "2026-06-01T10:00:01.000Z"),
                _ev_user_item("Run tests", "2026-06-01T10:00:01.001Z", "u-1"),
                _ev_agent_item("Running tests now.", "2026-06-01T10:05:00.000Z", "a-1", phase="commentary"),
                _resp_msg("assistant", "Running tests now.", "2026-06-01T10:05:00.002Z", msg_id="a-1", phase="commentary"),
                _resp_msg("user", "Run tests", "2026-06-01T10:01:00.000Z"),
                _ev_user_item("Run tests", "2026-06-01T10:01:00.001Z", "u-2"),
                _resp_msg("user", sysrem_text, "2026-06-01T10:01:05.000Z"),
                _ev_user_item(sysrem_text, "2026-06-01T10:01:05.001Z", "u-3"),
                {
                    "type": "response_item",
                    "timestamp": "2026-06-01T10:02:00.000Z",
                    "payload": {
                        "type": "agent_message",
                        "author": "/root/helper",
                        "recipient": "/root",
                        "content": [{"type": "input_text", "text": "Internal peer update"}],
                    },
                },
                _ev_agent_item(
                    "Async status ping.",
                    "2026-06-01T10:05:10.000Z",
                    "a-async",
                    phase="final_answer",
                    delivery="async",
                ),
                _resp_msg(
                    "user",
                    "<image name='shot.png'>",
                    "2026-06-01T10:05:20.000Z",
                    extra_content=[
                        {"type": "input_image", "image_url": "data:image/png;base64,AAAA"},
                        {"type": "text", "text": "Check this screenshot"},
                        {"type": "input_text", "text": "</image>"},
                    ],
                ),
                _ev_user_item("Check this screenshot", "2026-06-01T10:05:20.001Z", "u-4"),
                _ev_agent_item("Looks good.", "2026-06-01T10:06:00.000Z", "a-2", phase="final_answer"),
                _resp_msg("assistant", "Looks good.", "2026-06-01T10:06:00.002Z", msg_id="a-2", phase="final_answer"),
            ],
            trailing_raw='{"type": "event_msg", "payload": {"type": "item_comp',
        )

        conv = sb.extract_conversation(jsonl, detailed=False)
        self.assertEqual(
            [(m["role"], m["content"]) for m in conv],
            [
                ("user", "Run tests"),
                ("assistant", "Running tests now."),
                ("user", "Run tests"),
                ("user", sysrem_text),
                ("assistant", "Async status ping."),
                ("user", "Check this screenshot"),
                ("assistant", "Looks good."),
            ],
        )

        stats = sb.fast_jsonl_stats(jsonl, {})
        prev = sb.preview_session(jsonl, detailed=False)
        self.assertEqual(stats["userCount"], 4)
        self.assertEqual(stats["assistantCount"], 3)
        self.assertEqual(stats["messageCount"], 7)
        self.assertEqual(prev["messageCount"], stats["messageCount"])
        self.assertEqual(prev["userCount"], stats["userCount"])
        self.assertEqual(prev["assistantCount"], stats["assistantCount"])

        self.assertEqual(sb._summarize_turn_for_map(sysrem_text), "Keep going please.")

        conv_det = sb.extract_conversation(jsonl, detailed=True)
        sys_msgs = [m for m in conv_det if m["role"] == "system"]
        self.assertEqual(len(sys_msgs), 1)
        self.assertIn("Internal peer update", sys_msgs[0]["content"])

    def test_legacy_event_msg_and_response_item_pairing_and_noise_filter(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "legacy.jsonl",
            [
                _session_meta("legacy-1", cwd="/Users/example/demo", originator="codex-tui", source="cli"),
                _resp_msg("user", "<permissions instructions>Allow reads</permissions instructions>", "2026-06-01T10:00:00.000Z"),
                _resp_msg("user", "<task-notification>Job complete</task-notification>", "2026-06-01T10:00:00.100Z"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:01.000Z", "payload": {"type": "user_message", "message": "First prompt"}},
                _resp_msg("user", "First prompt", "2026-06-01T10:00:01.001Z"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:05.000Z", "payload": {"type": "agent_message", "message": "First reply"}},
                _resp_msg("assistant", "First reply", "2026-06-01T10:00:05.001Z"),
                _resp_msg("user", "First prompt", "2026-06-01T10:00:02.000Z"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:02.001Z", "payload": {"type": "user_message", "message": "First prompt"}},
                _resp_msg("user", "Standalone user steering", "2026-06-01T10:00:06.000Z"),
                {"type": "event_msg", "timestamp": "2026-06-01T10:00:07.000Z", "payload": {"type": "agent_message", "message": "Final legacy reply"}},
            ],
        )

        conv = sb.extract_conversation(jsonl, detailed=False)
        self.assertEqual(
            [(m["role"], m["content"]) for m in conv],
            [
                ("user", "First prompt"),
                ("assistant", "First reply"),
                ("user", "First prompt"),
                ("user", "Standalone user steering"),
                ("assistant", "Final legacy reply"),
            ],
        )
        stats = sb.fast_jsonl_stats(jsonl, {})
        self.assertEqual(stats["userCount"], 3)
        self.assertEqual(stats["assistantCount"], 2)
        self.assertEqual(stats["messageCount"], 5)

    def test_streaming_search_case_insensitive(self) -> None:
        s1 = self.codex_home / "sessions/2026/06/01/rollout-s1.jsonl"
        _write_jsonl(
            s1,
            [
                _session_meta("search-1"),
                _ev_user_item("Investigate QuantumFluxModule bug", "2026-06-01T10:00:00.000Z"),
                _ev_agent_item("Checking.", "2026-06-01T10:00:01.000Z"),
            ],
        )
        s2 = self.codex_home / "sessions/2026/06/01/rollout-s2.jsonl"
        _write_jsonl(
            s2,
            [
                _session_meta("search-2"),
                _ev_user_item("Unrelated task", "2026-06-01T10:00:00.000Z"),
                _ev_agent_item("Done.", "2026-06-01T10:00:01.000Z"),
            ],
        )

        res = sb.search_sessions_content("quantumfluxmodule")
        self.assertEqual(res["matches"], [{"id": "search-1", "title": "Investigate QuantumFluxModule bug"}])
        self.assertEqual(sb.search_sessions_content("   ")["matches"], [])


class TestExportsToolsMapsAndCache(BaseCodexTestCase):
    def _build_rich_rollout(self, path: Path) -> Path:
        long_output = "X" * (sb.TOOL_OUTPUT_MAX_CHARS + 250)
        patch_in_exec = (
            "*** Begin Patch\n"
            "*** Update File: src/app.py\n"
            "*** Add File: src/new_util.py\n"
            "*** Delete File: src/old_util.py\n"
            "*** Move to: src/renamed_util.py\n"
            "*** End Patch"
        )
        return _write_jsonl(
            path,
            [
                _session_meta("exp-1", cwd="/Users/example/demo"),
                _ev_user_item("Update the module", "2026-06-01T10:00:00.000Z", "u-1"),
                _ev_agent_item("Inspecting and patching.", "2026-06-01T10:00:05.000Z", "a-1", phase="commentary"),
                {
                    "type": "response_item",
                    "timestamp": "2026-06-01T10:00:06.000Z",
                    "payload": {
                        "type": "reasoning",
                        "encrypted_content": "SECRET_OPAQUE_BLOB",
                        "summary": [{"type": "summary_text", "text": "Internal thought"}],
                    },
                },
                {
                    "type": "response_item",
                    "timestamp": "2026-06-01T10:00:07.000Z",
                    "payload": {
                        "type": "custom_tool_call",
                        "name": "exec",
                        "call_id": "c-1",
                        "input": patch_in_exec,
                    },
                },
                {
                    "type": "event_msg",
                    "timestamp": "2026-06-01T10:00:08.000Z",
                    "payload": {
                        "type": "item_completed",
                        "item": {
                            "type": "CommandExecution",
                            "id": "cmd-1",
                            "command": "cat src/cmd_ref.py",
                            "parsed_cmd": [{"type": "read", "cmd": "cat src/cmd_ref.py", "path": "src/cmd_ref.py"}],
                        },
                    },
                },
                {
                    "type": "response_item",
                    "timestamp": "2026-06-01T10:00:09.000Z",
                    "payload": {
                        "type": "custom_tool_call_output",
                        "call_id": "c-1",
                        "output": [{"type": "input_text", "text": long_output}],
                    },
                },
                {
                    "type": "response_item",
                    "timestamp": "2026-06-01T10:00:10.000Z",
                    "payload": {
                        "type": "function_call",
                        "name": "read_file",
                        "call_id": "c-2",
                        "arguments": json.dumps({"file_path": "/Users/example/demo/config.json"}),
                    },
                },
                {
                    "type": "event_msg",
                    "timestamp": "2026-06-01T10:00:11.000Z",
                    "payload": {
                        "type": "item_completed",
                        "item": {
                            "type": "FileChange",
                            "id": "fc-1",
                            "changes": {
                                "src/changed.swift": {"type": "update", "unified_diff": "@@ -1 +1 @@", "move_path": "src/moved.swift"}
                            },
                            "stdout": "Applied",
                        },
                    },
                },
                {
                    "type": "event_msg",
                    "timestamp": "2026-06-01T10:00:12.000Z",
                    "payload": {
                        "type": "item_completed",
                        "item": {
                            "type": "ImageView",
                            "id": "img-1",
                            "path": "/Users/example/demo/preview.png",
                        },
                    },
                },
                {
                    "type": "event_msg",
                    "timestamp": "2026-06-01T10:00:13.000Z",
                    "payload": {"type": "item_completed", "item": {"type": "ContextCompaction", "id": "cmp-1"}},
                },
                {
                    "type": "compacted",
                    "timestamp": "2026-06-01T10:00:13.100Z",
                    "payload": {
                        "window_id": "w2",
                        "replacement_history": [{"role": "user", "content": "REPLAYED_MUST_NOT_APPEAR"}],
                    },
                },
                _ev_agent_item("All updates finished.", "2026-06-01T10:00:20.000Z", "a-2", phase="final_answer"),
            ],
        )

    def test_detailed_and_clean_exports_maps_truncation_and_file_refs(self) -> None:
        jsonl = self._build_rich_rollout(self.tmp / "rich.jsonl")
        meta = {
            "id": "exp-1",
            "cliSessionId": "exp-1",
            "title": "Rich Export Test",
            "projectName": "Demo Project",
            "projectPath": "/Users/example/demo",
            "sessionKind": "main",
            "lastActivityAt": 1780308000.0,
            "jsonlPath": str(jsonl),
        }

        out_clean = self.tmp / "out_clean"
        res_clean = sb.export_sessions(
            {
                "outputDir": str(out_clean),
                "format": "markdown",
                "detailed": False,
                "organizeByProject": True,
                "includeStructureMap": True,
                "structureMapFormat": "markdown",
                "structureMapLocation": "mapsSubfolder",
                "sessions": [meta],
            }
        )
        self.assertEqual(res_clean["errors"], [])
        item = res_clean["exported"][0]
        md_path = Path(item["path"])
        map_path = Path(item["mapPath"])
        self.assertEqual(md_path.parent.name, "Demo Project")
        self.assertEqual(map_path.parent.name, "Maps")
        self.assertEqual(map_path.parent.parent, md_path.parent)

        md_text = md_path.read_text(encoding="utf-8")
        self.assertIn("## User\n\nUpdate the module", md_text)
        self.assertIn("## Codex\n\nInspecting and patching.", md_text)
        self.assertNotIn("SECRET_OPAQUE_BLOB", md_text)
        self.assertNotIn("REPLAYED_MUST_NOT_APPEAR", md_text)
        self.assertNotIn("### Tool Use", md_text)

        map_text = map_path.read_text(encoding="utf-8")
        self.assertIn("`exec` ×1", map_text)
        for expected_file in (
            "src/app.py",
            "src/new_util.py",
            "src/old_util.py",
            "src/renamed_util.py",
            "src/cmd_ref.py",
            "/Users/example/demo/config.json",
            "src/changed.swift",
            "src/moved.swift",
            "/Users/example/demo/preview.png",
        ):
            self.assertIn(f"- `{expected_file}`", map_text)

        md_lines = md_text.splitlines()
        rows = re.findall(r"^\| (\d+) \| ([^|]+) \| [^|]* \| L(\d+)–L(\d+) \|", map_text, flags=re.MULTILINE)
        self.assertEqual(len(rows), 3)
        expected_headings = ["## User", "## Codex", "## Codex"]
        for row, exp_heading in zip(rows, expected_headings):
            _, _, s_line, e_line = row
            self.assertEqual(md_lines[int(s_line) - 1], exp_heading)
            self.assertLessEqual(int(e_line), len(md_lines))

        out_det = self.tmp / "out_det"
        res_det = sb.export_sessions(
            {
                "outputDir": str(out_det),
                "format": "markdown",
                "detailed": True,
                "includeStructureMap": True,
                "structureMapFormat": "json",
                "structureMapLocation": "besideTranscript",
                "sessions": [meta],
            }
        )
        self.assertEqual(res_det["errors"], [])
        det_item = res_det["exported"][0]
        det_md = Path(det_item["path"]).read_text(encoding="utf-8")
        self.assertIn("🔧 Tool: exec", det_md)
        self.assertIn("... [truncated 250 chars]", det_md)
        self.assertNotIn("SECRET_OPAQUE_BLOB", det_md)
        self.assertNotIn("Internal thought", det_md)
        self.assertNotIn("REPLAYED_MUST_NOT_APPEAR", det_md)
        self.assertEqual(det_md.count("Context compacted"), 1)

        det_lines = det_md.splitlines()
        map_data = json.loads(Path(det_item["mapPath"]).read_text(encoding="utf-8"))
        self.assertEqual(map_data["turn_counts"]["user"], 1)
        self.assertEqual(map_data["turn_counts"]["assistant"], 2)
        self.assertEqual(map_data["turn_counts"]["total"], len(map_data["turns"]))
        for turn in map_data["turns"]:
            head = det_lines[turn["start_line"] - 1]
            self.assertTrue(head.startswith(("## ", "### ")))

        for fmt, marker in (("html", "Codex"), ("json", '"message_count": 3')):
            res_fmt = sb.export_sessions(
                {
                    "outputDir": str(self.tmp / f"out_{fmt}"),
                    "format": fmt,
                    "detailed": False,
                    "sessions": [meta],
                }
            )
            self.assertEqual(res_fmt["errors"], [])
            content = Path(res_fmt["exported"][0]["path"]).read_text(encoding="utf-8")
            self.assertIn(marker, content)

    def test_collision_safety_suffixes(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "coll.jsonl",
            [
                _session_meta("c-1"),
                _ev_user_item("Hi", "2026-06-01T10:00:00.000Z"),
                _ev_agent_item("Hello", "2026-06-01T10:00:01.000Z"),
            ],
        )
        meta = {
            "id": "c-1",
            "cliSessionId": "c-1",
            "title": "Same Title",
            "projectName": "Demo",
            "sessionKind": "main",
            "lastActivityAt": 1780308000.0,
            "jsonlPath": str(jsonl),
        }
        out_dir = self.tmp / "coll_out"
        res1 = sb.export_sessions({"outputDir": str(out_dir), "format": "markdown", "sessions": [meta, meta]})
        res2 = sb.export_sessions({"outputDir": str(out_dir), "format": "markdown", "sessions": [meta]})
        paths = [Path(e["path"]).name for e in res1["exported"] + res2["exported"]]
        self.assertEqual(len(set(paths)), 3)
        self.assertTrue(any(p.endswith(" (2).md") for p in paths))
        self.assertTrue(any(p.endswith(" (3).md") for p in paths))

    def test_cache_version_invalidation(self) -> None:
        jsonl = _write_jsonl(
            self.tmp / "cache.jsonl",
            [
                _session_meta("cache-1"),
                _ev_user_item("One", "2026-06-01T10:00:00.000Z", "u-1"),
                _ev_agent_item("Two", "2026-06-01T10:00:01.000Z", "a-1"),
            ],
        )
        st = jsonl.stat()
        stale_entry = {
            "cacheVersion": sb.INDEX_CACHE_VERSION - 1,
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
            "userCount": 99,
            "assistantCount": 99,
            "messageCount": 198,
        }
        cache = {str(jsonl): stale_entry}
        recomputed = sb.fast_jsonl_stats(jsonl, cache)
        self.assertIsNot(recomputed, stale_entry)
        self.assertEqual(recomputed["cacheVersion"], sb.INDEX_CACHE_VERSION)
        self.assertEqual(recomputed["messageCount"], 2)

        hit = sb.fast_jsonl_stats(jsonl, cache)
        self.assertIs(hit, recomputed)

    def test_zero_mutation_and_cli_subprocess_roundtrip(self) -> None:
        s_path = self.codex_home / "sessions/2026/06/04/rollout-cli-1234.jsonl"
        _write_jsonl(
            s_path,
            [
                _session_meta("cli-1234", cwd="/Users/example/demo"),
                _ev_user_item("Subprocess needle text", "2026-06-04T10:00:00.000Z"),
                _ev_agent_item("Subprocess reply", "2026-06-04T10:00:01.000Z"),
            ],
        )
        _create_state_db(
            self.codex_home / "state_5.sqlite",
            threads=[{"id": "cli-1234", "name": "CLI Roundtrip", "is_pinned": 1, "archived": 0}],
        )

        before = _snapshot_tree(self.codex_home)
        env = dict(os.environ)

        r_list = subprocess.run(
            [sys.executable, str(BRIDGE_SCRIPT), "list"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        list_data = json.loads(r_list.stdout)
        self.assertEqual(list_data["count"], 1)
        sess = list_data["sessions"][0]

        r_prev = subprocess.run(
            [sys.executable, str(BRIDGE_SCRIPT), "preview", "--jsonl", sess["jsonlPath"]],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        prev_data = json.loads(r_prev.stdout)
        self.assertEqual(prev_data["messageCount"], sess["messageCount"])

        r_search = subprocess.run(
            [sys.executable, str(BRIDGE_SCRIPT), "search", "--query", "needle"],
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        search_data = json.loads(r_search.stdout)
        self.assertEqual(len(search_data["matches"]), 1)

        out_dir = self.tmp / "cli_out"
        payload = {
            "outputDir": str(out_dir),
            "format": "markdown",
            "includeStructureMap": True,
            "sessions": [sess],
        }
        r_exp = subprocess.run(
            [sys.executable, str(BRIDGE_SCRIPT), "export"],
            input=json.dumps(payload),
            env=env,
            capture_output=True,
            text=True,
            check=True,
        )
        exp_data = json.loads(r_exp.stdout)
        self.assertEqual(exp_data["errors"], [])
        self.assertEqual(len(exp_data["exported"]), 1)

        after = _snapshot_tree(self.codex_home)
        self.assertEqual(before, after)


if __name__ == "__main__":
    unittest.main()
