#!/usr/bin/env python3

from __future__ import annotations

import argparse
import html as html_lib
import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple


DEFAULT_CODEX_HOME = Path.home() / ".codex"
CODEX_HOME: Optional[Path] = None

CACHE_DIR = Path.home() / "Library" / "Caches" / "io.github.jpress05.Codistill"
INDEX_CACHE_VERSION = 1
INDEX_CACHE_PATH = CACHE_DIR / f"index_cache_v{INDEX_CACHE_VERSION}.json"

DEFAULT_EXPORT_DIR = "~/Desktop/Codex logs"
TOOL_OUTPUT_MAX_CHARS = 16000

SCRATCH_KEY = "__scratch__"
SCRATCH_NAME = "Scratch / No Project"

KIND_LABELS = {
    "main": "Main Session",
    "subagent": "Side Session (Subagent)",
    "fork": "Side Session (Fork)",
}

ROLE_LABELS = {
    "user": "User",
    "assistant": "Codex",
    "tool_use": "Tool Use",
    "tool_result": "Tool Result",
    "system": "System",
}

INVALID_FILENAME_CHARS = re.compile(r'[/:\x00-\x1f<>\\|?*"]+')
MULTISPACE_RE = re.compile(r"\s+")
XML_TAG_RE = re.compile(r"<[^>]+>")
SYSTEM_REMINDER_RE = re.compile(
    r"<system-reminder>.*?</system-reminder>", re.DOTALL | re.IGNORECASE
)
APPLY_PATCH_FILE_RE = re.compile(
    r"^\*\*\* (?:Update File|Add File|Delete File|Move to):\s*(.+)$",
    re.MULTILINE,
)
IMAGE_WRAPPER_TAG_RE = re.compile(r"^\s*</?image(?:\s+[^>]*)?>\s*$", re.IGNORECASE)
STATE_DB_RE = re.compile(r"^state_(\d+)\.sqlite$")
UUID_IN_NAME_RE = re.compile(
    r"([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})"
)

NON_HUMAN_WRAPPER_TAGS = (
    "environment_context",
    "permissions instructions",
    "INSTRUCTIONS",
    "collaboration_mode",
    "user_instructions",
    "guardian_context_omission",
    "turn_aborted",
    "subagent_notification",
    "task-notification",
)
NON_HUMAN_WRAPPER_RES = [
    re.compile(rf"<{re.escape(tag)}(?:\s[^>]*)?>.*?</{re.escape(tag)}>", re.DOTALL | re.IGNORECASE)
    for tag in NON_HUMAN_WRAPPER_TAGS
]
NON_HUMAN_SINGLETON_TAG_RE = re.compile(
    r"<(?:environment_context|guardian_context_omission|turn_aborted|subagent_notification|task-notification)\s*/?>",
    re.IGNORECASE,
)

JSON_PATH_KEYS = (
    "file_path",
    "path",
    "notebook_path",
    "TargetFile",
    "AbsolutePath",
    "filepath",
    "filename",
)


def _get_codex_home() -> Path:
    env_home = os.environ.get("CODEX_HOME")
    if env_home and env_home.strip():
        return Path(os.path.expanduser(env_home.strip()))
    if CODEX_HOME is not None:
        return Path(CODEX_HOME)
    return DEFAULT_CODEX_HOME


def _get_cache_path() -> Path:
    env_cache = os.environ.get("CODISTILL_CACHE_PATH")
    if env_cache and env_cache.strip():
        return Path(os.path.expanduser(env_cache.strip()))
    return INDEX_CACHE_PATH


def _truncate_text(text: str, max_chars: int = TOOL_OUTPUT_MAX_CHARS) -> str:
    if len(text) <= max_chars:
        return text
    extra = len(text) - max_chars
    return f"{text[:max_chars]}\n... [truncated {extra} chars]"


def _is_non_human_user_text(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return True
    if stripped.startswith("# AGENTS.md instructions for "):
        return True
    remainder = stripped
    for pat in NON_HUMAN_WRAPPER_RES:
        remainder = pat.sub("", remainder)
    remainder = NON_HUMAN_SINGLETON_TAG_RE.sub("", remainder)
    return not remainder.strip()


def _extract_plain_text(content: Any) -> str:
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, dict):
                itype = item.get("type")
                if itype in ("text", "Text", "input_text", "output_text"):
                    t = item.get("text")
                    if isinstance(t, str) and t.strip():
                        if IMAGE_WRAPPER_TAG_RE.match(t):
                            continue
                        parts.append(t.strip())
            elif isinstance(item, str) and item.strip():
                parts.append(item.strip())
        return "\n".join(parts)
    return ""


def _extract_questions_text(questions: Any) -> str:
    if not isinstance(questions, list):
        return ""
    lines: List[str] = []
    for q in questions:
        if isinstance(q, str) and q.strip():
            lines.append(q.strip())
        elif isinstance(q, dict):
            q_text = q.get("question") or q.get("text") or q.get("prompt") or ""
            if isinstance(q_text, str) and q_text.strip():
                lines.append(q_text.strip())
    return "\n".join(lines)


def _format_tool_output_value(output: Any) -> str:
    if output is None:
        return ""
    if isinstance(output, str):
        return output
    if isinstance(output, list):
        parts: List[str] = []
        for item in output:
            if isinstance(item, dict):
                itype = item.get("type")
                if itype in ("input_text", "text", "output_text"):
                    t = item.get("text")
                    if isinstance(t, str):
                        parts.append(t)
                elif itype in ("input_image", "image", "local_image"):
                    parts.append("[image]")
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            elif isinstance(item, str):
                parts.append(item)
        return "\n".join(parts)
    if isinstance(output, dict):
        return json.dumps(output, indent=2, ensure_ascii=False)
    return str(output)


def _parse_iso_ts(ts_str: str) -> Optional[float]:
    try:
        dt = datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
        return dt.timestamp()
    except Exception:
        return None


def _to_epoch_sec(val: Any) -> Optional[float]:
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)) and val > 0:
        return float(val) / 1000.0 if val > 1e11 else float(val)
    if isinstance(val, str) and val.strip():
        return _parse_iso_ts(val.strip())
    return None


def _clean_preview(text: str, max_len: int = 100) -> Optional[str]:
    t = SYSTEM_REMINDER_RE.sub("", text)
    t = XML_TAG_RE.sub("", t).strip()
    if not t:
        return None
    if t.startswith("tool_use_id") or "[Request interrupted" in t:
        return None
    t = MULTISPACE_RE.sub(" ", t).strip()
    if len(t) < 2:
        return None
    return t[:max_len]


def _is_scratch_cwd(cwd: str) -> bool:
    if not cwd or not cwd.strip():
        return True
    c = cwd.strip()
    if c.startswith("/tmp") or c.startswith("/private/tmp") or c.startswith("/var/folders"):
        return True
    if "scratch-workspaces" in c or "codex-scratch" in c:
        return True
    return False


def _normalize_project(cwd: Optional[str]) -> Tuple[str, str, str, bool]:
    if cwd and cwd.strip():
        clean = cwd.strip().rstrip("/") or "/"
        if _is_scratch_cwd(clean):
            return SCRATCH_KEY, SCRATCH_NAME, clean, True
        name = Path(clean).name or clean
        return clean, name, clean, False
    return SCRATCH_KEY, SCRATCH_NAME, "", True


def _classify_source(originator: Optional[str], raw_source: Any) -> str:
    if isinstance(originator, str) and originator.strip():
        orig_l = originator.strip().lower()
        tokens = set(re.split(r"[^a-z0-9]+", orig_l))
        if "desktop" in tokens or orig_l == "codex":
            return "app"
        if tokens & {"vscode", "cursor", "windsurf", "jetbrains", "ide"}:
            return "ide"
        if tokens & {"cli", "tui", "exec"}:
            return "cli"

    if isinstance(raw_source, str) and raw_source.strip():
        src_l = raw_source.strip().lower()
        if src_l in ("app", "desktop", "codex_desktop", "codex desktop"):
            return "app"
        if src_l in ("vscode", "ide", "cursor", "windsurf", "jetbrains"):
            return "ide"
        if src_l in ("cli", "exec", "tui"):
            return "cli"

    return "unknown"


def _extract_id_from_filename(jsonl_path: Path) -> str:
    match = UUID_IN_NAME_RE.search(jsonl_path.stem)
    if match:
        return match.group(1)
    return jsonl_path.stem


def _safe_json_dumps_pretty(val: Any) -> str:
    if isinstance(val, str):
        stripped = val.strip()
        if stripped.startswith("{") or stripped.startswith("["):
            try:
                return json.dumps(json.loads(stripped), indent=2, ensure_ascii=False)
            except Exception:
                pass
        return val
    return json.dumps(val, indent=2, ensure_ascii=False)


def _format_file_change_input(changes: Any) -> str:
    if not isinstance(changes, dict):
        return _truncate_text(_safe_json_dumps_pretty(changes))
    parts: List[str] = []
    for fpath, detail in changes.items():
        if isinstance(detail, dict):
            ctype = detail.get("type", "change")
            move_path = detail.get("move_path")
            header = f"{ctype}: {fpath}" + (f" -> {move_path}" if move_path else "")
            parts.append(header)
            diff = detail.get("unified_diff")
            if isinstance(diff, str) and diff.strip():
                parts.append(diff.strip())
            elif isinstance(detail.get("content"), str) and detail["content"].strip():
                parts.append(detail["content"].strip())
        else:
            parts.append(f"{fpath}: {detail}")
    return _truncate_text("\n\n".join(parts))


def _stream_rollout(
    jsonl_path: Path,
    detailed: bool = False,
    meta_out: Optional[Dict[str, Any]] = None,
) -> Iterator[Dict[str, str]]:
    uses_item_completed = False
    meta_is_attached_fork = False
    seen_task_started = False
    seen_ev_asst_ids: Set[str] = set()

    pending_resp_user: Optional[Dict[str, str]] = None
    awaiting_paired_resp_user = False

    pending_resp_asst: Optional[Tuple[Optional[str], Dict[str, str]]] = None
    awaiting_paired_resp_asst = False

    last_was_compaction_item = False

    def _record_ts(ts_str: str) -> None:
        if meta_out is None or not isinstance(ts_str, str) or not ts_str:
            return
        ts = _parse_iso_ts(ts_str)
        if ts is None:
            return
        first_ts = meta_out.get("firstTs")
        last_ts = meta_out.get("lastTs")
        if first_ts is None or ts < first_ts:
            meta_out["firstTs"] = ts
        if last_ts is None or ts > last_ts:
            meta_out["lastTs"] = ts

    def _flush_pending_user() -> Iterator[Dict[str, str]]:
        nonlocal pending_resp_user
        if pending_resp_user is not None:
            msg = pending_resp_user
            pending_resp_user = None
            yield msg

    def _flush_pending_asst() -> Iterator[Dict[str, str]]:
        nonlocal pending_resp_asst
        if pending_resp_asst is not None:
            _, msg = pending_resp_asst
            pending_resp_asst = None
            yield msg

    def _flush_all() -> Iterator[Dict[str, str]]:
        yield from _flush_pending_user()
        yield from _flush_pending_asst()

    with open(jsonl_path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
            except Exception:
                continue
            if not isinstance(entry, dict):
                continue

            etype = entry.get("type")
            payload = entry.get("payload")
            ts_raw = entry.get("timestamp")
            ts_str = ts_raw if isinstance(ts_raw, str) else ""

            if not isinstance(payload, dict):
                payload = {}

            if etype == "session_meta":
                if meta_out is not None:
                    sid = payload.get("id") or payload.get("session_id")
                    if isinstance(sid, str) and sid.strip() and not meta_out.get("sessionId"):
                        meta_out["sessionId"] = sid.strip()
                    cwd = payload.get("cwd")
                    if isinstance(cwd, str) and cwd.strip() and not meta_out.get("cwd"):
                        meta_out["cwd"] = cwd.strip()
                    orig = payload.get("originator")
                    if isinstance(orig, str) and orig.strip() and not meta_out.get("originator"):
                        meta_out["originator"] = orig.strip()
                    if "source" in payload and meta_out.get("rawSource") is None:
                        meta_out["rawSource"] = payload.get("source")
                    ts_src = payload.get("thread_source")
                    if isinstance(ts_src, str) and ts_src.strip():
                        meta_out["threadSource"] = ts_src.strip()
                    nick = payload.get("agent_nickname")
                    if isinstance(nick, str) and nick.strip():
                        meta_out["agentNickname"] = nick.strip()
                    forked = payload.get("forked_from_id")
                    if isinstance(forked, str) and forked.strip():
                        meta_out["forkedFromId"] = forked.strip()
                    meta_ts = payload.get("timestamp")
                    if isinstance(meta_ts, str) and meta_ts.strip():
                        meta_out["metaTs"] = _parse_iso_ts(meta_ts.strip())

                    src_obj = payload.get("source")
                    parent_id: Optional[str] = None
                    is_subagent = False
                    if isinstance(payload.get("parent_thread_id"), str) and payload["parent_thread_id"].strip():
                        parent_id = payload["parent_thread_id"].strip()
                        is_subagent = True
                    if isinstance(src_obj, dict) and "subagent" in src_obj:
                        is_subagent = True
                        sub_val = src_obj.get("subagent")
                        if isinstance(sub_val, dict):
                            ts_spawn = sub_val.get("thread_spawn")
                            if isinstance(ts_spawn, dict):
                                sp_parent = ts_spawn.get("parent_thread_id")
                                if isinstance(sp_parent, str) and sp_parent.strip() and not parent_id:
                                    parent_id = sp_parent.strip()
                                sp_nick = ts_spawn.get("agent_nickname")
                                if isinstance(sp_nick, str) and sp_nick.strip() and not meta_out.get("agentNickname"):
                                    meta_out["agentNickname"] = sp_nick.strip()
                    if isinstance(ts_src, str) and ts_src.strip() in ("subagent", "guardian_review"):
                        is_subagent = True
                    if is_subagent:
                        meta_out["isSubagent"] = True
                    if parent_id and not meta_out.get("parentThreadId"):
                        meta_out["parentThreadId"] = parent_id

                if payload.get("forked_from_id") and payload.get("attached_thread"):
                    meta_is_attached_fork = True
                continue

            if etype == "turn_context":
                if meta_out is not None:
                    cwd = payload.get("cwd")
                    if isinstance(cwd, str) and cwd.strip() and not meta_out.get("cwd"):
                        meta_out["cwd"] = cwd.strip()
                    model = payload.get("model")
                    if isinstance(model, str) and model.strip() and not meta_out.get("model"):
                        meta_out["model"] = model.strip()
                continue

            if etype == "event_msg":
                ptype = payload.get("type")

                if ptype == "task_started":
                    seen_task_started = True
                    continue

                if ptype == "item_completed":
                    uses_item_completed = True
                    item = payload.get("item")
                    if not isinstance(item, dict):
                        continue
                    itype = item.get("type")

                    if itype == "UserMessage":
                        pending_resp_user = None
                        yield from _flush_pending_asst()
                        awaiting_paired_resp_asst = False
                        text = _extract_plain_text(item.get("content"))
                        if text:
                            _record_ts(ts_str)
                            yield {"role": "user", "content": text, "timestamp": ts_str}
                        last_was_compaction_item = False
                        continue

                    if itype == "AgentMessage":
                        yield from _flush_pending_user()
                        awaiting_paired_resp_user = False
                        item_id = item.get("id")
                        if isinstance(item_id, str) and item_id:
                            seen_ev_asst_ids.add(item_id)
                        if pending_resp_asst is not None:
                            pending_resp_asst = None
                        text = _extract_plain_text(item.get("content"))
                        if not text and item.get("questions"):
                            text = _extract_questions_text(item.get("questions"))
                        if text:
                            _record_ts(ts_str)
                            yield {"role": "assistant", "content": text, "timestamp": ts_str}
                        last_was_compaction_item = False
                        continue

                    if itype == "ContextCompaction":
                        if detailed:
                            yield from _flush_all()
                            awaiting_paired_resp_user = False
                            awaiting_paired_resp_asst = False
                            yield {
                                "role": "system",
                                "content": "ℹ️ System: Context compacted",
                                "timestamp": ts_str,
                            }
                        last_was_compaction_item = True
                        continue

                    if detailed and itype in ("McpToolCall", "Extension", "FileChange", "ImageView"):
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        last_was_compaction_item = False

                        if itype == "McpToolCall":
                            server = item.get("server") or item.get("appName") or "mcp"
                            tool = item.get("tool") or item.get("actionName") or "call"
                            tool_label = f"{server}.{tool}"
                            args_str = _safe_json_dumps_pretty(item.get("arguments", {}))
                            yield {
                                "role": "tool_use",
                                "content": f"🔧 Tool: {tool_label}\nInput: {_truncate_text(args_str)}",
                                "timestamp": ts_str,
                            }
                            result = item.get("result")
                            if result is not None and result != "" and result != {}:
                                res_str = _truncate_text(_format_tool_output_value(result))
                                if res_str.strip():
                                    yield {
                                        "role": "tool_result",
                                        "content": f"📤 Result:\n{res_str}",
                                        "timestamp": ts_str,
                                    }
                        elif itype == "Extension":
                            kind = item.get("kind") or "extension"
                            inp_obj: Dict[str, Any] = {}
                            if item.get("action") is not None:
                                inp_obj["action"] = item["action"]
                            if item.get("query") is not None:
                                inp_obj["query"] = item["query"]
                            yield {
                                "role": "tool_use",
                                "content": f"🔧 Tool: {kind}\nInput: {_truncate_text(_safe_json_dumps_pretty(inp_obj))}",
                                "timestamp": ts_str,
                            }
                            results = item.get("results")
                            if results is not None and results != "" and results != []:
                                res_str = _truncate_text(_format_tool_output_value(results))
                                if res_str.strip():
                                    yield {
                                        "role": "tool_result",
                                        "content": f"📤 Result:\n{res_str}",
                                        "timestamp": ts_str,
                                    }
                        elif itype == "FileChange":
                            change_str = _format_file_change_input(item.get("changes"))
                            yield {
                                "role": "tool_use",
                                "content": f"🔧 Tool: FileChange\nInput: {change_str}",
                                "timestamp": ts_str,
                            }
                            out_parts: List[str] = []
                            stdout_val = item.get("stdout")
                            stderr_val = item.get("stderr")
                            if isinstance(stdout_val, str) and stdout_val.strip():
                                out_parts.append(stdout_val.strip())
                            if isinstance(stderr_val, str) and stderr_val.strip():
                                out_parts.append(f"stderr: {stderr_val.strip()}")
                            if out_parts:
                                yield {
                                    "role": "tool_result",
                                    "content": f"📤 Result:\n{_truncate_text(chr(10).join(out_parts))}",
                                    "timestamp": ts_str,
                                }
                        elif itype == "ImageView":
                            path_val = item.get("path") or ""
                            yield {
                                "role": "tool_use",
                                "content": f"🔧 Tool: ImageView\nInput: {json.dumps({'path': path_val}, ensure_ascii=False)}",
                                "timestamp": ts_str,
                            }
                        continue

                    continue

                if ptype == "user_message":
                    consumed_pending = pending_resp_user is not None
                    pending_resp_user = None
                    yield from _flush_pending_asst()
                    awaiting_paired_resp_asst = False
                    text = _extract_plain_text(payload.get("message", ""))
                    if text and not _is_non_human_user_text(text):
                        _record_ts(ts_str)
                        yield {"role": "user", "content": text, "timestamp": ts_str}
                        awaiting_paired_resp_user = not consumed_pending
                    last_was_compaction_item = False
                    continue

                if ptype == "agent_message":
                    yield from _flush_pending_user()
                    awaiting_paired_resp_user = False
                    consumed_pending = pending_resp_asst is not None
                    pending_resp_asst = None
                    text = _extract_plain_text(payload.get("message", ""))
                    if text:
                        _record_ts(ts_str)
                        yield {"role": "assistant", "content": text, "timestamp": ts_str}
                        awaiting_paired_resp_asst = not consumed_pending
                    last_was_compaction_item = False
                    continue

                if ptype == "context_compacted":
                    if detailed:
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        yield {
                            "role": "system",
                            "content": "ℹ️ System: Context compacted",
                            "timestamp": ts_str,
                        }
                    last_was_compaction_item = True
                    continue

                if ptype == "turn_aborted":
                    if detailed:
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        reason = payload.get("reason")
                        suffix = f" ({reason})" if isinstance(reason, str) and reason.strip() else ""
                        yield {
                            "role": "system",
                            "content": f"ℹ️ System: Turn aborted{suffix}",
                            "timestamp": ts_str,
                        }
                    continue

                continue

            if etype == "response_item":
                ptype = payload.get("type")

                if ptype == "message":
                    role = payload.get("role")
                    if role in ("developer", "system"):
                        continue

                    if role == "user":
                        if uses_item_completed:
                            continue
                        if meta_is_attached_fork and not seen_task_started:
                            continue
                        if awaiting_paired_resp_user:
                            awaiting_paired_resp_user = False
                            continue
                        text = _extract_plain_text(payload.get("content"))
                        if _is_non_human_user_text(text):
                            continue
                        yield from _flush_all()
                        awaiting_paired_resp_asst = False
                        pending_resp_user = {"role": "user", "content": text, "timestamp": ts_str}
                        _record_ts(ts_str)
                        last_was_compaction_item = False
                        continue

                    if role == "assistant":
                        item_id = payload.get("id")
                        if isinstance(item_id, str) and item_id and item_id in seen_ev_asst_ids:
                            continue
                        if uses_item_completed:
                            continue
                        if awaiting_paired_resp_asst:
                            awaiting_paired_resp_asst = False
                            continue
                        text = _extract_plain_text(payload.get("content"))
                        if not text:
                            continue
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        pending_resp_asst = (
                            item_id if isinstance(item_id, str) else None,
                            {"role": "assistant", "content": text, "timestamp": ts_str},
                        )
                        _record_ts(ts_str)
                        last_was_compaction_item = False
                        continue

                    continue

                if ptype in ("function_call", "custom_tool_call", "web_search_call", "local_shell_call"):
                    if detailed:
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        last_was_compaction_item = False
                        tool_name = payload.get("name") or ptype
                        namespace = payload.get("namespace")
                        if isinstance(namespace, str) and namespace.strip() and "." not in str(tool_name):
                            tool_name = f"{namespace.strip()}.{tool_name}"
                        if ptype == "custom_tool_call":
                            raw_inp = payload.get("input", "")
                        elif ptype == "function_call":
                            raw_inp = payload.get("arguments", {})
                        elif ptype == "web_search_call":
                            raw_inp = payload.get("action") or payload.get("query") or {}
                        else:
                            raw_inp = payload.get("action") or payload.get("command") or {}
                        inp_str = _truncate_text(_safe_json_dumps_pretty(raw_inp))
                        yield {
                            "role": "tool_use",
                            "content": f"🔧 Tool: {tool_name}\nInput: {inp_str}",
                            "timestamp": ts_str,
                        }
                    continue

                if ptype in ("function_call_output", "custom_tool_call_output"):
                    if detailed:
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        last_was_compaction_item = False
                        out_str = _truncate_text(_format_tool_output_value(payload.get("output")))
                        yield {
                            "role": "tool_result",
                            "content": f"📤 Result:\n{out_str}",
                            "timestamp": ts_str,
                        }
                    continue

                if ptype == "agent_message":
                    if detailed:
                        yield from _flush_all()
                        awaiting_paired_resp_user = False
                        awaiting_paired_resp_asst = False
                        last_was_compaction_item = False
                        author = payload.get("author") or "agent"
                        recipient = payload.get("recipient") or "agent"
                        text = _extract_plain_text(payload.get("content"))
                        if text:
                            yield {
                                "role": "system",
                                "content": f"ℹ️ System: Inter-agent message ({author} → {recipient}):\n{text}",
                                "timestamp": ts_str,
                            }
                    continue

                continue

            if etype == "compacted":
                if detailed and not last_was_compaction_item:
                    yield from _flush_all()
                    awaiting_paired_resp_user = False
                    awaiting_paired_resp_asst = False
                    msg = payload.get("message")
                    if isinstance(msg, str) and msg.strip():
                        content = f"ℹ️ System: Context compacted\n{msg.strip()}"
                    else:
                        content = "ℹ️ System: Context compacted"
                    yield {
                        "role": "system",
                        "content": content,
                        "timestamp": ts_str,
                    }
                last_was_compaction_item = False
                continue

    yield from _flush_all()


def extract_conversation(jsonl_path: Path, detailed: bool = False) -> List[Dict[str, str]]:
    return list(_stream_rollout(jsonl_path, detailed=detailed))


def load_cache() -> Dict[str, Dict[str, Any]]:
    cache_path = _get_cache_path()
    try:
        if cache_path.exists():
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def save_cache(cache: Dict[str, Dict[str, Any]]) -> None:
    cache_path = _get_cache_path()
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(cache), encoding="utf-8")
        tmp.replace(cache_path)
    except Exception:
        pass


def fast_jsonl_stats(jsonl_path: Path, cache: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    stat = jsonl_path.stat()
    key = str(jsonl_path)
    cached = cache.get(key)
    if (
        cached
        and cached.get("cacheVersion") == INDEX_CACHE_VERSION
        and cached.get("mtime_ns") == stat.st_mtime_ns
        and cached.get("size") == stat.st_size
    ):
        return cached

    meta: Dict[str, Any] = {
        "sessionId": None,
        "cwd": None,
        "originator": None,
        "rawSource": None,
        "threadSource": None,
        "agentNickname": None,
        "forkedFromId": None,
        "parentThreadId": None,
        "isSubagent": False,
        "model": None,
        "firstTs": None,
        "lastTs": None,
        "metaTs": None,
    }
    user_count = 0
    assistant_count = 0
    first_user_preview: Optional[str] = None

    try:
        for msg in _stream_rollout(jsonl_path, detailed=False, meta_out=meta):
            role = msg.get("role")
            if role == "user":
                user_count += 1
                if first_user_preview is None:
                    cleaned = _clean_preview(msg.get("content", ""))
                    if cleaned:
                        first_user_preview = cleaned
            elif role == "assistant":
                assistant_count += 1
    except Exception:
        pass

    result: Dict[str, Any] = {
        "cacheVersion": INDEX_CACHE_VERSION,
        "mtime_ns": stat.st_mtime_ns,
        "size": stat.st_size,
        "sessionId": meta.get("sessionId"),
        "userCount": user_count,
        "assistantCount": assistant_count,
        "messageCount": user_count + assistant_count,
        "firstTs": meta.get("firstTs") or meta.get("metaTs"),
        "lastTs": meta.get("lastTs") or meta.get("metaTs"),
        "cwd": meta.get("cwd"),
        "originator": meta.get("originator"),
        "rawSource": meta.get("rawSource"),
        "threadSource": meta.get("threadSource"),
        "agentNickname": meta.get("agentNickname"),
        "forkedFromId": meta.get("forkedFromId"),
        "parentThreadId": meta.get("parentThreadId"),
        "isSubagent": bool(meta.get("isSubagent")),
        "model": meta.get("model"),
        "firstUserPreview": first_user_preview,
    }
    cache[key] = result
    return result


def _load_session_index(codex_home: Path) -> Dict[str, Dict[str, Any]]:
    idx_path = codex_home / "session_index.jsonl"
    result: Dict[str, Dict[str, Any]] = {}
    if not idx_path.exists():
        return result
    try:
        with open(idx_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except Exception:
                    continue
                if not isinstance(obj, dict):
                    continue
                tid = obj.get("id")
                if not isinstance(tid, str) or not tid.strip():
                    continue
                tid = tid.strip()
                name = obj.get("thread_name")
                updated_ts = _to_epoch_sec(obj.get("updated_at"))
                prev = result.get(tid)
                if prev is not None and updated_ts is not None and prev.get("updatedAt") is not None:
                    if updated_ts < prev["updatedAt"]:
                        continue
                if isinstance(name, str) and name.strip():
                    result[tid] = {"name": name.strip(), "updatedAt": updated_ts}
    except Exception:
        pass
    return result


def _find_state_db(codex_home: Path) -> Optional[Path]:
    versioned: List[Tuple[int, Path]] = []
    try:
        for p in codex_home.iterdir():
            if not p.is_file():
                continue
            m = STATE_DB_RE.match(p.name)
            if m:
                versioned.append((int(m.group(1)), p))
    except Exception:
        return None
    if versioned:
        versioned.sort(key=lambda item: item[0], reverse=True)
        return versioned[0][1]
    fallback = codex_home / "state.sqlite"
    return fallback if fallback.is_file() else None


def _connect_sqlite_readonly(db_path: Path) -> Optional[sqlite3.Connection]:
    uri_immutable = f"file:{db_path}?mode=ro&immutable=1"
    try:
        return sqlite3.connect(uri_immutable, uri=True)
    except Exception:
        pass
    uri_ro = f"file:{db_path}?mode=ro"
    try:
        return sqlite3.connect(uri_ro, uri=True)
    except Exception:
        return None


def _load_sqlite_enrichment(codex_home: Path) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, str]]:
    db_path = _find_state_db(codex_home)
    if db_path is None:
        return {}, {}

    threads_by_id: Dict[str, Dict[str, Any]] = {}
    spawn_edges: Dict[str, str] = {}

    conn = _connect_sqlite_readonly(db_path)
    if conn is None:
        return {}, {}

    desired_cols = (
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
    )

    try:
        cur = conn.cursor()
        tables = {
            row[0]
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "threads" in tables:
            existing_cols = {
                row[1] for row in cur.execute("PRAGMA table_info(threads)").fetchall()
            }
            cols = [c for c in desired_cols if c in existing_cols]
            if "id" in cols:
                col_sql = ", ".join(f'"{c}"' for c in cols)
                for row in cur.execute(f"SELECT {col_sql} FROM threads").fetchall():
                    rec = dict(zip(cols, row))
                    tid = rec.get("id")
                    if isinstance(tid, str) and tid.strip():
                        threads_by_id[tid.strip()] = rec

        if "thread_spawn_edges" in tables:
            edge_cols = {
                row[1]
                for row in cur.execute("PRAGMA table_info(thread_spawn_edges)").fetchall()
            }
            if "child_thread_id" in edge_cols and "parent_thread_id" in edge_cols:
                for child_id, parent_id in cur.execute(
                    "SELECT child_thread_id, parent_thread_id FROM thread_spawn_edges"
                ).fetchall():
                    if (
                        isinstance(child_id, str)
                        and child_id.strip()
                        and isinstance(parent_id, str)
                        and parent_id.strip()
                    ):
                        spawn_edges[child_id.strip()] = parent_id.strip()
    except Exception:
        return {}, {}
    finally:
        try:
            conn.close()
        except Exception:
            pass

    return threads_by_id, spawn_edges


def discover_sessions() -> Dict[str, Any]:
    codex_home = _get_codex_home()
    cache = load_cache()
    cache_dirty = False

    rollout_entries: List[Tuple[Path, bool]] = []
    sessions_dir = codex_home / "sessions"
    if sessions_dir.exists():
        for p in sorted(sessions_dir.rglob("*.jsonl")):
            if p.is_file():
                rollout_entries.append((p, False))

    archived_dir = codex_home / "archived_sessions"
    if archived_dir.exists():
        for p in sorted(archived_dir.rglob("*.jsonl")):
            if p.is_file():
                rollout_entries.append((p, True))

    index_meta = _load_session_index(codex_home)
    sqlite_threads, spawn_edges = _load_sqlite_enrichment(codex_home)

    sessions: List[Dict[str, Any]] = []
    by_session_id: Dict[str, Dict[str, Any]] = {}
    seen_paths: Set[str] = set()

    for jsonl_path, archived_by_dir in rollout_entries:
        resolved_str = str(jsonl_path)
        if resolved_str in seen_paths:
            continue
        seen_paths.add(resolved_str)

        prev_cached = cache.get(resolved_str)
        stats = fast_jsonl_stats(jsonl_path, cache)
        if prev_cached is not stats:
            cache_dirty = True

        if stats.get("messageCount", 0) == 0:
            continue

        session_id = stats.get("sessionId") or _extract_id_from_filename(jsonl_path)
        sq = sqlite_threads.get(session_id) or {}
        idx_entry = index_meta.get(session_id) or {}

        originator = stats.get("originator") or sq.get("originator")
        raw_source = stats.get("rawSource")
        if raw_source is None:
            raw_source = sq.get("source")
            if isinstance(raw_source, str) and raw_source.strip().startswith("{"):
                try:
                    raw_source = json.loads(raw_source)
                except Exception:
                    pass
        source = _classify_source(originator, raw_source)

        sq_thread_source = sq.get("thread_source")
        thread_source = stats.get("threadSource") or (
            sq_thread_source if isinstance(sq_thread_source, str) else None
        )
        sq_attached_parent = sq.get("attached_thread_parent_id")
        if not isinstance(sq_attached_parent, str) or not sq_attached_parent.strip():
            sq_attached_parent = None
        else:
            sq_attached_parent = sq_attached_parent.strip()

        is_subagent = (
            bool(stats.get("isSubagent"))
            or (isinstance(raw_source, dict) and "subagent" in raw_source)
            or (thread_source in ("subagent", "guardian_review"))
            or (session_id in spawn_edges)
        )

        session_kind = "main"
        parent_id: Optional[str] = None
        if is_subagent:
            session_kind = "subagent"
            parent_id = stats.get("parentThreadId") or spawn_edges.get(session_id)
            if not parent_id and isinstance(raw_source, dict):
                sub_val = raw_source.get("subagent")
                if isinstance(sub_val, dict):
                    ts_spawn = sub_val.get("thread_spawn")
                    if isinstance(ts_spawn, dict):
                        sp_parent = ts_spawn.get("parent_thread_id")
                        if isinstance(sp_parent, str) and sp_parent.strip():
                            parent_id = sp_parent.strip()
        elif stats.get("forkedFromId") or sq_attached_parent:
            session_kind = "fork"
            parent_id = stats.get("forkedFromId") or sq_attached_parent

        raw_cwd = stats.get("cwd") or sq.get("cwd")
        proj_key, proj_name, proj_path, is_scratch = _normalize_project(
            raw_cwd if isinstance(raw_cwd, str) else None
        )

        agent_nickname = stats.get("agentNickname") or sq.get("agent_nickname")
        idx_name = idx_entry.get("name")
        sq_name = sq.get("name")
        sq_title = sq.get("title")
        sq_title_clean = _clean_preview(sq_title, max_len=100) if isinstance(sq_title, str) else None

        title = (
            (idx_name.strip() if isinstance(idx_name, str) and idx_name.strip() else None)
            or (sq_name.strip() if isinstance(sq_name, str) and sq_name.strip() else None)
            or sq_title_clean
            or stats.get("firstUserPreview")
            or (f"Subagent: {agent_nickname}" if isinstance(agent_nickname, str) and agent_nickname.strip() else None)
            or f"Codex Session {session_id[:8]}"
        )

        file_mtime = jsonl_path.stat().st_mtime
        created_at = (
            stats.get("firstTs")
            or _to_epoch_sec(sq.get("created_at_ms"))
            or _to_epoch_sec(sq.get("created_at"))
            or file_mtime
        )
        last_activity_at = (
            stats.get("lastTs")
            or _to_epoch_sec(sq.get("updated_at_ms"))
            or _to_epoch_sec(sq.get("updated_at"))
            or idx_entry.get("updatedAt")
            or file_mtime
        )

        model = stats.get("model")
        if not model and isinstance(sq.get("model"), str) and sq["model"].strip():
            model = sq["model"].strip()

        rec: Dict[str, Any] = {
            "id": session_id,
            "cliSessionId": session_id,
            "title": title,
            "projectKey": proj_key,
            "projectName": proj_name,
            "projectPath": proj_path,
            "isScratch": is_scratch,
            "createdAt": float(created_at),
            "lastActivityAt": float(last_activity_at),
            "sessionKind": session_kind,
            "isSideSession": session_kind != "main",
            "parentSessionId": parent_id,
            "parentTitle": None,
            "isArchived": bool(archived_by_dir or sq.get("archived")),
            "isStarred": bool(sq.get("is_pinned", False)),
            "source": source,
            "model": model,
            "jsonlPath": resolved_str,
            "fileSizeBytes": stats["size"],
            "messageCount": stats["messageCount"],
            "userCount": stats["userCount"],
            "assistantCount": stats["assistantCount"],
            "preview": stats.get("firstUserPreview") or "",
        }
        sessions.append(rec)
        by_session_id[session_id] = rec

    for s in sessions:
        pid = s.get("parentSessionId")
        if not pid:
            continue
        if pid in by_session_id:
            parent_rec = by_session_id[pid]
            s["parentTitle"] = parent_rec["title"]
            if s["source"] == "unknown" and parent_rec["source"] != "unknown":
                s["source"] = parent_rec["source"]
        elif pid in index_meta and index_meta[pid].get("name"):
            s["parentTitle"] = index_meta[pid]["name"]
        elif pid in sqlite_threads:
            psq = sqlite_threads[pid]
            pname = psq.get("name")
            ptitle = psq.get("title")
            if isinstance(pname, str) and pname.strip():
                s["parentTitle"] = pname.strip()
            elif isinstance(ptitle, str) and ptitle.strip():
                s["parentTitle"] = _clean_preview(ptitle, max_len=100)

    name_to_keys: Dict[str, Set[str]] = {}
    for s in sessions:
        name_to_keys.setdefault(s["projectName"], set()).add(s["projectKey"])
    for s in sessions:
        if len(name_to_keys.get(s["projectName"], set())) > 1 and not s["isScratch"] and s["projectPath"]:
            p = Path(s["projectPath"])
            if p.parent.name:
                s["projectName"] = f"{p.parent.name}/{p.name}"

    if cache_dirty:
        save_cache(cache)

    sessions.sort(key=lambda x: x["lastActivityAt"], reverse=True)

    return {
        "sessions": sessions,
        "count": len(sessions),
        "generatedAt": datetime.now().timestamp(),
    }


def preview_session(jsonl_path: Path, detailed: bool = False) -> Dict[str, Any]:
    if not jsonl_path.exists():
        return {"error": f"Transcript file not found: {jsonl_path}", "messages": []}

    messages = extract_conversation(jsonl_path, detailed=detailed)
    user_count = sum(1 for m in messages if m.get("role") == "user")
    assistant_count = sum(1 for m in messages if m.get("role") == "assistant")
    tool_count = sum(1 for m in messages if m.get("role") in ("tool_use", "tool_result"))

    return {
        "jsonlPath": str(jsonl_path),
        "detailed": detailed,
        "messageCount": len(messages),
        "userCount": user_count,
        "assistantCount": assistant_count,
        "toolCount": tool_count,
        "messages": messages,
    }


def sanitize_title_for_filename(title: str, max_len: int = 140) -> str:
    cleaned = re.sub(r":\s+", " - ", title)
    cleaned = INVALID_FILENAME_CHARS.sub(" ", cleaned)
    cleaned = MULTISPACE_RE.sub(" ", cleaned).strip(" .")
    if not cleaned:
        cleaned = "Untitled Conversation"
    if len(cleaned) > max_len:
        cleaned = cleaned[:max_len].rstrip(" .")
    return cleaned


def format_export_stem(title: str, epoch_sec: float) -> str:
    dt = datetime.fromtimestamp(epoch_sec)
    date_str = dt.strftime("%d_%m_%Y")
    safe_title = sanitize_title_for_filename(title)
    return f"{safe_title} ({date_str})"


def resolve_unique_path(directory: Path, stem: str, ext: str, used: Set[Path]) -> Path:
    candidate = directory / f"{stem}.{ext}"
    idx = 2
    while candidate in used or candidate.exists():
        candidate = directory / f"{stem} ({idx}).{ext}"
        idx += 1
    used.add(candidate)
    return candidate


def write_markdown(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    title = meta.get("title") or "Codex Conversation"
    project = meta.get("projectName") or ""
    session_kind = meta.get("sessionKind") or "main"
    parent_title = meta.get("parentTitle")
    session_id = meta.get("cliSessionId") or meta.get("id") or ""
    kind_label = KIND_LABELS.get(session_kind, session_kind)

    header_parts: List[str] = [f"# {title}\n\n"]
    if project:
        header_parts.append(f"- **Project:** {project}\n")
    header_parts.append(f"- **Type:** {kind_label}\n")
    if parent_title:
        header_parts.append(f"- **Parent Session:** {parent_title}\n")
    header_parts.append(f"- **Date:** {date_label}\n")
    if session_id:
        header_parts.append(f"- **Session ID:** `{session_id}`\n")
    header_parts.append(f"- **Messages:** {len(conversation)}\n")
    header_parts.append("\n---\n\n")

    header_str = "".join(header_parts)
    line_cursor = 1 + header_str.count("\n")
    line_ranges: List[Tuple[int, int]] = []
    chunks: List[str] = [header_str]

    for msg in conversation:
        role = msg.get("role", "")
        content = msg.get("content", "")
        if role == "user":
            heading = "## User\n\n"
        elif role == "assistant":
            heading = "## Codex\n\n"
        elif role == "tool_use":
            heading = "### Tool Use\n\n"
        elif role == "tool_result":
            heading = "### Tool Result\n\n"
        elif role == "system":
            heading = "### System\n\n"
        else:
            heading = f"## {role}\n\n"

        block = f"{heading}{content}\n\n---\n\n"
        start_line = line_cursor
        block_lines = block.count("\n")
        end_line = max(start_line, line_cursor + block_lines - 1)
        line_ranges.append((start_line, end_line))
        line_cursor += block_lines
        chunks.append(block)

    full_text = "".join(chunks)
    output_path.write_text(full_text, encoding="utf-8")
    return line_ranges, max(1, line_cursor - 1)


def write_json(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    payload = {
        "title": meta.get("title") or "Codex Conversation",
        "project": meta.get("projectName") or "",
        "project_path": meta.get("projectPath") or "",
        "session_kind": meta.get("sessionKind") or "main",
        "parent_session_id": meta.get("parentSessionId"),
        "parent_title": meta.get("parentTitle"),
        "session_id": meta.get("cliSessionId") or meta.get("id") or "",
        "date": date_label,
        "message_count": len(conversation),
        "messages": conversation,
    }
    text = json.dumps(payload, indent=2, ensure_ascii=False)
    output_path.write_text(text, encoding="utf-8")
    total_lines = text.count("\n") + 1
    line_ranges: List[Tuple[int, int]] = []
    lines = text.splitlines()
    msg_starts = [i + 1 for i, ln in enumerate(lines) if ln == "    {"]
    for idx, start in enumerate(msg_starts):
        end = (msg_starts[idx + 1] - 1) if idx + 1 < len(msg_starts) else total_lines - 2
        line_ranges.append((start, max(start, end)))
    return line_ranges, total_lines


def write_html(
    output_path: Path,
    conversation: List[Dict[str, str]],
    meta: Dict[str, Any],
    date_label: str,
) -> Tuple[List[Tuple[int, int]], int]:
    title = html_lib.escape(meta.get("title") or "Codex Conversation")
    project = html_lib.escape(meta.get("projectName") or "")
    session_kind = meta.get("sessionKind") or "main"
    kind_label = html_lib.escape(KIND_LABELS.get(session_kind, session_kind))
    parent_title = meta.get("parentTitle")
    parent_html = (
        f"<span>Parent: {html_lib.escape(parent_title)}</span>" if parent_title else ""
    )

    header_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>{title}</title>
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "SF Pro Text", "Helvetica Neue", sans-serif;
    line-height: 1.6;
    color: #1d1d1f;
    background: #fafafa;
    max-width: 820px;
    margin: 0 auto;
    padding: 36px 24px 64px;
  }}
  header {{
    border-bottom: 1px solid #e5e5ea;
    padding-bottom: 18px;
    margin-bottom: 28px;
  }}
  h1 {{
    font-size: 24px;
    font-weight: 600;
    margin: 0 0 8px;
    letter-spacing: -0.02em;
  }}
  .meta {{
    display: flex;
    flex-wrap: wrap;
    gap: 14px;
    color: #6e6e73;
    font-size: 13px;
  }}
  .msg {{
    background: #fff;
    border: 1px solid #e8e8ed;
    border-radius: 10px;
    padding: 16px 20px;
    margin-bottom: 14px;
  }}
  .msg.user {{ border-left: 3px solid #007aff; }}
  .msg.assistant {{ border-left: 3px solid #8e8e93; }}
  .msg.tool_use, .msg.tool_result {{
    background: #f5f5f7;
    border-left: 3px solid #aeaeb2;
    font-size: 13px;
  }}
  .msg.system {{
    background: #f9f9fb;
    border-left: 3px solid #c7c7cc;
    font-size: 13px;
  }}
  .role {{
    font-size: 12px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.04em;
    color: #6e6e73;
    margin-bottom: 8px;
  }}
  .content {{
    white-space: pre-wrap;
    word-wrap: break-word;
    font-size: 14.5px;
  }}
</style>
</head>
<body>
<header>
  <h1>{title}</h1>
  <div class="meta">
    <span>Project: {project}</span>
    <span>{kind_label}</span>
    {parent_html}
    <span>{html_lib.escape(date_label)}</span>
    <span>{len(conversation)} messages</span>
  </div>
</header>
"""

    parts: List[str] = [header_html]
    line_cursor = 1 + header_html.count("\n")
    line_ranges: List[Tuple[int, int]] = []

    for msg in conversation:
        role = msg.get("role", "message")
        safe_role = html_lib.escape(role)
        label = html_lib.escape(ROLE_LABELS.get(role, role))
        content = html_lib.escape(msg.get("content", ""))
        block = (
            f'<div class="msg {safe_role}"><div class="role">{label}</div>'
            f'<div class="content">{content}</div></div>\n'
        )
        start_line = line_cursor
        block_lines = block.count("\n")
        end_line = max(start_line, line_cursor + block_lines - 1)
        line_ranges.append((start_line, end_line))
        line_cursor += block_lines
        parts.append(block)

    parts.append("</body>\n</html>\n")
    output_path.write_text("".join(parts), encoding="utf-8")
    return line_ranges, line_cursor + 2


def _add_file_ref(val: Any, files_seen: List[str], files_set: Set[str]) -> None:
    if not isinstance(val, str):
        return
    cleaned = val.strip()
    if not cleaned or cleaned in files_set:
        return
    files_set.add(cleaned)
    files_seen.append(cleaned)


def _extract_patch_paths(text: str, files_seen: List[str], files_set: Set[str]) -> None:
    if "*** " not in text:
        return
    for match in APPLY_PATCH_FILE_RE.finditer(text):
        _add_file_ref(match.group(1), files_seen, files_set)


def _extract_json_arg_paths(obj: Any, files_seen: List[str], files_set: Set[str]) -> None:
    if isinstance(obj, dict):
        for pk in JSON_PATH_KEYS:
            if pk in obj:
                _add_file_ref(obj[pk], files_seen, files_set)
        for v in obj.values():
            if isinstance(v, str) and "*** " in v:
                _extract_patch_paths(v, files_seen, files_set)


def _extract_tools_and_files(jsonl_path: Path) -> Tuple[Dict[str, int], List[str]]:
    tool_counts: Dict[str, int] = {}
    files_seen: List[str] = []
    files_set: Set[str] = set()

    def _inc_tool(name: Any) -> None:
        if isinstance(name, str) and name.strip():
            key = name.strip()
            tool_counts[key] = tool_counts.get(key, 0) + 1

    try:
        with open(jsonl_path, "r", encoding="utf-8", errors="replace") as f:
            for line in f:
                if not (
                    '"custom_tool_call"' in line
                    or '"function_call"' in line
                    or '"web_search_call"' in line
                    or '"local_shell_call"' in line
                    or '"McpToolCall"' in line
                    or '"Extension"' in line
                    or '"FileChange"' in line
                    or '"ImageView"' in line
                    or '"CommandExecution"' in line
                ):
                    continue
                try:
                    entry = json.loads(line)
                except Exception:
                    continue
                if not isinstance(entry, dict):
                    continue

                etype = entry.get("type")
                payload = entry.get("payload")
                if not isinstance(payload, dict):
                    continue

                if etype == "response_item":
                    ptype = payload.get("type")
                    if ptype == "custom_tool_call":
                        _inc_tool(payload.get("name") or "custom_tool_call")
                        inp = payload.get("input")
                        if isinstance(inp, str):
                            _extract_patch_paths(inp, files_seen, files_set)
                        elif isinstance(inp, dict):
                            _extract_json_arg_paths(inp, files_seen, files_set)
                    elif ptype == "function_call":
                        name = payload.get("name") or "function_call"
                        ns = payload.get("namespace")
                        if isinstance(ns, str) and ns.strip() and "." not in str(name):
                            name = f"{ns.strip()}.{name}"
                        _inc_tool(name)
                        args = payload.get("arguments")
                        if isinstance(args, str):
                            _extract_patch_paths(args, files_seen, files_set)
                            try:
                                parsed = json.loads(args)
                                _extract_json_arg_paths(parsed, files_seen, files_set)
                            except Exception:
                                pass
                        elif isinstance(args, dict):
                            _extract_json_arg_paths(args, files_seen, files_set)
                    elif ptype == "web_search_call":
                        _inc_tool("web_search_call")
                    elif ptype == "local_shell_call":
                        _inc_tool("local_shell_call")
                        action = payload.get("action")
                        if isinstance(action, dict):
                            _extract_json_arg_paths(action, files_seen, files_set)

                elif etype == "event_msg" and payload.get("type") == "item_completed":
                    item = payload.get("item")
                    if not isinstance(item, dict):
                        continue
                    itype = item.get("type")
                    if itype == "McpToolCall":
                        server = item.get("server") or item.get("appName") or "mcp"
                        tool = item.get("tool") or item.get("actionName") or "call"
                        _inc_tool(f"{server}.{tool}")
                        _extract_json_arg_paths(item.get("arguments"), files_seen, files_set)
                    elif itype == "Extension":
                        _inc_tool(item.get("kind") or "extension")
                    elif itype == "FileChange":
                        _inc_tool("FileChange")
                        changes = item.get("changes")
                        if isinstance(changes, dict):
                            for fpath, detail in changes.items():
                                _add_file_ref(fpath, files_seen, files_set)
                                if isinstance(detail, dict):
                                    _add_file_ref(detail.get("move_path"), files_seen, files_set)
                    elif itype == "ImageView":
                        _inc_tool("ImageView")
                        _add_file_ref(item.get("path"), files_seen, files_set)
                    elif itype == "CommandExecution":
                        parsed_cmd = item.get("parsed_cmd")
                        if isinstance(parsed_cmd, list):
                            for cmd_item in parsed_cmd:
                                if isinstance(cmd_item, dict):
                                    _add_file_ref(cmd_item.get("path"), files_seen, files_set)
    except Exception:
        pass

    return tool_counts, files_seen


def _summarize_turn_for_map(content: str, max_len: int = 110) -> str:
    cleaned = SYSTEM_REMINDER_RE.sub("", content)
    cleaned = XML_TAG_RE.sub("", cleaned)
    cleaned = MULTISPACE_RE.sub(" ", cleaned).strip()
    if not cleaned:
        return "(system / non-text turn)"
    if len(cleaned) > max_len:
        return cleaned[: max_len - 1].rstrip() + "…"
    return cleaned


def _build_structure_map_data(
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> Dict[str, Any]:
    title = meta.get("title") or "Codex Conversation"
    project = meta.get("projectName") or ""
    session_kind = meta.get("sessionKind") or "main"
    kind_label = KIND_LABELS.get(session_kind, session_kind)
    parent_title = meta.get("parentTitle")
    session_id = meta.get("cliSessionId") or meta.get("id") or ""

    total_chars = sum(len(m.get("content", "")) for m in conversation)
    est_tokens = max(1, total_chars // 4)
    user_turns = sum(1 for m in conversation if m.get("role") == "user")
    asst_turns = sum(1 for m in conversation if m.get("role") == "assistant")

    tool_counts, files_touched = _extract_tools_and_files(jsonl_path)
    top_tools = dict(sorted(tool_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:15])

    turns: List[Dict[str, Any]] = []
    for idx, msg in enumerate(conversation, start=1):
        role = ROLE_LABELS.get(msg.get("role", ""), msg.get("role", ""))
        ts_raw = msg.get("timestamp", "")
        time_str = ""
        if isinstance(ts_raw, str) and ts_raw:
            ts_val = _parse_iso_ts(ts_raw)
            if ts_val is not None:
                time_str = datetime.fromtimestamp(ts_val).strftime("%H:%M")

        start_line: Optional[int] = None
        end_line: Optional[int] = None
        if idx - 1 < len(line_ranges):
            start_line, end_line = line_ranges[idx - 1]

        toks = max(1, len(msg.get("content", "")) // 4)
        summary = _summarize_turn_for_map(msg.get("content", ""))
        turns.append(
            {
                "index": idx,
                "role": role,
                "time": time_str,
                "start_line": start_line,
                "end_line": end_line,
                "estimated_tokens": toks,
                "summary": summary,
            }
        )

    return {
        "title": title,
        "transcript_file": companion_path.name,
        "total_lines": total_lines,
        "estimated_tokens": est_tokens,
        "project": project,
        "session_kind": session_kind,
        "kind_label": kind_label,
        "parent_title": parent_title,
        "session_id": session_id,
        "date": date_label,
        "turn_counts": {
            "total": len(conversation),
            "user": user_turns,
            "assistant": asst_turns,
        },
        "tools_used": top_tools,
        "files_referenced": files_touched[:40],
        "files_referenced_total": len(files_touched),
        "turns": turns,
    }


def write_structure_map(
    map_path: Path,
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> None:
    data = _build_structure_map_data(
        companion_path=companion_path,
        jsonl_path=jsonl_path,
        conversation=conversation,
        line_ranges=line_ranges,
        total_lines=total_lines,
        meta=meta,
        date_label=date_label,
    )

    out: List[str] = [
        f"# Structure Map: {data['title']}\n",
        f"- **Transcript File:** `{data['transcript_file']}` ({data['total_lines']:,} lines, ~{data['estimated_tokens']:,} tokens)\n",
    ]
    if data["project"]:
        out.append(f"- **Project:** {data['project']}\n")
    out.append(f"- **Type:** {data['kind_label']}\n")
    if data["parent_title"]:
        out.append(f"- **Parent Session:** {data['parent_title']}\n")
    out.append(f"- **Date:** {data['date']}\n")
    if data["session_id"]:
        out.append(f"- **Session ID:** `{data['session_id']}`\n")
    tc = data["turn_counts"]
    out.append(f"- **Turns:** {tc['total']} total ({tc['user']} user, {tc['assistant']} assistant)\n")

    if data["tools_used"]:
        tools_str = ", ".join(f"`{k}` ×{v}" for k, v in data["tools_used"].items())
        out.append(f"\n## Tools Used\n\n{tools_str}\n")

    if data["files_referenced"]:
        out.append("\n## Files Referenced\n\n")
        for fp in data["files_referenced"]:
            out.append(f"- `{fp}`\n")
        extra = data["files_referenced_total"] - len(data["files_referenced"])
        if extra > 0:
            out.append(f"- *…and {extra} more*\n")

    out.append("\n## Turn Index\n\n")
    out.append("| # | Role | Time | Lines | ~Tokens | Summary |\n")
    out.append("|---:|---|---|---|---:|---|\n")

    for t in data["turns"]:
        if t["start_line"] is not None and t["end_line"] is not None:
            lines_col = f"L{t['start_line']}–L{t['end_line']}"
        else:
            lines_col = "—"
        summary = t["summary"].replace("|", "\\|")
        out.append(
            f"| {t['index']} | {t['role']} | {t['time']} | {lines_col} | {t['estimated_tokens']:,} | {summary} |\n"
        )

    map_path.write_text("".join(out), encoding="utf-8")


def write_structure_map_json(
    map_path: Path,
    companion_path: Path,
    jsonl_path: Path,
    conversation: List[Dict[str, str]],
    line_ranges: List[Tuple[int, int]],
    total_lines: int,
    meta: Dict[str, Any],
    date_label: str,
) -> None:
    data = _build_structure_map_data(
        companion_path=companion_path,
        jsonl_path=jsonl_path,
        conversation=conversation,
        line_ranges=line_ranges,
        total_lines=total_lines,
        meta=meta,
        date_label=date_label,
    )
    payload = {
        "title": data["title"],
        "transcript_file": data["transcript_file"],
        "total_lines": data["total_lines"],
        "estimated_tokens": data["estimated_tokens"],
        "project": data["project"],
        "session_kind": data["session_kind"],
        "parent_title": data["parent_title"],
        "session_id": data["session_id"],
        "date": data["date"],
        "turn_counts": data["turn_counts"],
        "tools_used": data["tools_used"],
        "files_referenced": data["files_referenced"],
        "turns": data["turns"],
    }
    map_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")


def export_sessions(payload: Dict[str, Any]) -> Dict[str, Any]:
    output_dir = Path(os.path.expanduser(payload.get("outputDir") or DEFAULT_EXPORT_DIR))
    fmt = (payload.get("format") or "markdown").lower()
    detailed = bool(payload.get("detailed", False))
    date_field = payload.get("dateField") or "lastActivityAt"
    organize_by_project = bool(payload.get("organizeByProject", False))
    include_structure_map = bool(payload.get("includeStructureMap", False))
    structure_map_format = (payload.get("structureMapFormat") or "markdown").lower()
    if structure_map_format not in ("markdown", "json"):
        structure_map_format = "markdown"
    structure_map_location = payload.get("structureMapLocation") or "besideTranscript"
    items = payload.get("sessions") or []

    ext_map = {"markdown": "md", "html": "html", "json": "json"}
    if fmt not in ext_map:
        return {"error": f"Unsupported format: {fmt}", "exported": [], "skipped": [], "errors": []}
    ext = ext_map[fmt]

    output_dir.mkdir(parents=True, exist_ok=True)

    exported: List[Dict[str, Any]] = []
    skipped: List[str] = []
    errors: List[str] = []
    used_paths: Set[Path] = set()

    for item in items:
        jsonl_str = item.get("jsonlPath")
        title = item.get("title") or "Untitled Conversation"
        if not jsonl_str:
            errors.append(f"Missing jsonlPath for {title}")
            continue

        jsonl_path = Path(jsonl_str)
        if not jsonl_path.exists():
            errors.append(f"File missing for {title}")
            continue

        try:
            conversation = extract_conversation(jsonl_path, detailed=detailed)
            if not conversation:
                skipped.append(title)
                continue

            epoch_val = (
                item.get(date_field)
                or item.get("lastActivityAt")
                or item.get("createdAt")
                or jsonl_path.stat().st_mtime
            )
            epoch_sec = float(epoch_val)
            dt = datetime.fromtimestamp(epoch_sec)
            date_label = dt.strftime("%d_%m_%Y %H:%M")

            target_dir = output_dir
            if organize_by_project:
                proj_folder = sanitize_title_for_filename(item.get("projectName") or SCRATCH_NAME, max_len=80)
                target_dir = output_dir / proj_folder
                target_dir.mkdir(parents=True, exist_ok=True)

            stem = format_export_stem(title, epoch_sec)
            out_path = resolve_unique_path(target_dir, stem, ext, used_paths)

            if fmt == "markdown":
                line_ranges, total_lines = write_markdown(out_path, conversation, item, date_label)
            elif fmt == "html":
                line_ranges, total_lines = write_html(out_path, conversation, item, date_label)
            elif fmt == "json":
                line_ranges, total_lines = write_json(out_path, conversation, item, date_label)
            else:
                line_ranges, total_lines = [], 0

            map_path_str: Optional[str] = None
            if include_structure_map:
                map_dir = (target_dir / "Maps") if structure_map_location == "mapsSubfolder" else target_dir
                map_dir.mkdir(parents=True, exist_ok=True)
                map_ext = "map.json" if structure_map_format == "json" else "map.md"
                map_path = map_dir / f"{out_path.stem}.{map_ext}"
                map_writer = write_structure_map_json if structure_map_format == "json" else write_structure_map
                map_writer(
                    map_path=map_path,
                    companion_path=out_path,
                    jsonl_path=jsonl_path,
                    conversation=conversation,
                    line_ranges=line_ranges,
                    total_lines=total_lines,
                    meta=item,
                    date_label=date_label,
                )
                map_path_str = str(map_path)

            exported.append(
                {
                    "id": item.get("id"),
                    "title": title,
                    "path": str(out_path),
                    "mapPath": map_path_str,
                    "messageCount": len(conversation),
                }
            )
        except Exception as exc:
            errors.append(f"{title}: {exc}")

    return {
        "outputDir": str(output_dir),
        "exported": exported,
        "skipped": skipped,
        "errors": errors,
    }


def search_sessions_content(query: str, max_results: int = 100) -> Dict[str, Any]:
    q = query.strip().lower()
    if not q:
        return {"query": query, "matches": []}

    q_bytes = q.encode("utf-8")
    index = discover_sessions()
    matches: List[Dict[str, Any]] = []

    for s in index["sessions"]:
        jsonl_path = Path(s["jsonlPath"])
        if not jsonl_path.exists():
            continue
        try:
            with open(jsonl_path, "rb") as f:
                for raw in f:
                    if q_bytes in raw.lower():
                        matches.append({"id": s["id"], "title": s["title"]})
                        break
            if len(matches) >= max_results:
                break
        except Exception:
            continue

    return {"query": query, "matches": matches}


def main() -> int:
    parser = argparse.ArgumentParser(description="Codistill Python Bridge")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="List all discovered Codex sessions as JSON")

    p_prev = sub.add_parser("preview", help="Preview a session's messages")
    p_prev.add_argument("--jsonl", required=True, help="Path to JSONL file")
    p_prev.add_argument("--detailed", action="store_true", help="Include tool calls and system events")

    sub.add_parser("export", help="Export sessions specified via JSON on stdin")

    p_search = sub.add_parser("search", help="Full-text search across transcripts")
    p_search.add_argument("--query", required=True, help="Search query")

    args = parser.parse_args()

    if args.cmd == "list":
        result = discover_sessions()
    elif args.cmd == "preview":
        result = preview_session(Path(args.jsonl), detailed=args.detailed)
    elif args.cmd == "export":
        raw = sys.stdin.read()
        payload = json.loads(raw) if raw.strip() else {}
        result = export_sessions(payload)
    elif args.cmd == "search":
        result = search_sessions_content(args.query)
    else:
        result = {"error": f"Unknown command: {args.cmd}"}

    sys.stdout.write(json.dumps(result, ensure_ascii=False))
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
