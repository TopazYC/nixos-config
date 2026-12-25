import io
import json
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

module = runpy.run_path(str(Path(__file__).with_name("codex-markless.py")))
Rollout = module["Rollout"]


class ShortcutTest(unittest.TestCase):
    @patch("subprocess.check_output")
    def test_active_pane(self, query):
        thread = uuid4()
        agents = [
            {"window_id": "abcd-1", "harness_id": "codex", "agent_session_id": str(thread)},
            {"window_id": "abce-2", "harness_id": "codex", "agent_session_id": str(uuid4())},
            {"window_id": "other", "harness_id": "other", "agent_session_id": str(uuid4())},
        ]
        query.return_value = json.dumps({"agents": agents})
        lookup = module["active_thread"]
        self.assertEqual(lookup("work", "abcd"), thread)
        query.assert_called_once_with(["tuios", "list-agents", "-s", "work", "--json"])
        for pane in ("abc", "other", "missing"):
            with self.assertRaises(ValueError):
                lookup("work", pane)


def event(role, text, phase=None, timestamp=None):
    kind = "text" if role == "UserMessage" else "Text"
    item = {"type": role, "phase": phase, "content": [{"type": kind, "text": text}]}
    record = {"type": "event_msg", "timestamp": timestamp,
              "payload": {"type": "item_completed", "item": item}}
    return (json.dumps(record, ensure_ascii=False) + "\n").encode()


class SideChatTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.sessions = Path(directory.name) / "sessions"
        self.sessions.mkdir()
        self.parent = self.create("user")

    def create(self, source, parent=None, data=b"", cwd="/project"):
        thread = uuid4()
        path = self.sessions / f"rollout-test-{thread}.jsonl"
        meta = {"type": "session_meta", "payload": {
            "id": str(thread), "thread_source": source, "forked_from_id": str(parent), "cwd": cwd,
        }}
        path.write_bytes(json.dumps(meta).encode() + b"\n" + data)
        return thread

    def test_recency_and_isolation(self):
        first = event("UserMessage", "第一行\n第二行", timestamp="2026-12-01T01:00:00Z")
        newer = event("UserMessage", "新问题", timestamp="2026-12-02T01:00:00Z")
        latest = event("AgentMessage", "回答", "final_answer", "2026-12-03T01:00:00Z")
        a = self.create("tui_side_chat", self.parent, first + latest)
        b = self.create("tui_side_chat", self.parent, newer)
        self.create("tui_side_chat", uuid4(), newer)
        self.create("tui_side_chat", self.parent)
        self.create("user", self.parent, first)
        chats = module["chat_list"](self.sessions, self.parent)
        self.assertEqual([(t, title) for _, t, title in chats],
                         [(a, "第一行 第二行"), (b, "新问题")])
        self.assertEqual(module["main_thread"](self.sessions, a), self.parent)
        self.assertEqual(module["main_thread"](self.sessions, self.parent), self.parent)

    @patch("subprocess.run")
    def test_history(self, run):
        question = event("UserMessage", "旧问题", timestamp="2025-01-01T00:00:00Z")
        old = self.create("user", data=question, cwd="/another/project")
        side = self.create("tui_side_chat", old, question)
        self.create("guardian_review", data=question)
        index = self.sessions.parent / "session_index.jsonl"
        index.write_text(json.dumps({"id": str(old), "thread_name": "旧\n会话"}))
        self.assertEqual([(t, title) for _, t, title in module["chat_list"](self.sessions)],
                         [(old, "[project] 旧 会话")])
        run.return_value = subprocess.CompletedProcess([], 0, f"\n{old}\tmain\n")
        self.assertEqual(module["choose_history"](self.sessions), old)
        run.side_effect = [subprocess.CompletedProcess([], 0, f"tab\n{old}\tmain\n"),
                           subprocess.CompletedProcess([], 0, f"{side}\tside\n")]
        self.assertEqual(module["choose_history"](self.sessions), side)
        self.assertIn(str(side), run.call_args.kwargs["input"])

    @patch("subprocess.call", return_value=0)
    @patch("subprocess.check_output")
    def test_shell_split_uses_exact_thread(self, query, split):
        side = self.create("tui_side_chat", self.parent)
        env = dict(CODEX_HOME=str(self.sessions.parent), TUIOS_PANE_ID="pane",
                   TUIOS_SESSION="test", CODEX_MARKLESS_BIN="codex-markless",
                   CODEX_THREAD_ID=str(side))
        with patch.dict(os.environ, env), patch.object(sys, "argv", ["codex-markless", "--split"]):
            self.assertEqual(module["main"](), 0)
        query.assert_not_called()
        self.assertEqual(split.call_args_list[0].args[0],
                         ["tuios", "zoom-window", "-w", "pane", "-s", "test", "--off"])
        self.assertIn("--no-focus", split.call_args.args[0])
        self.assertEqual(split.call_args.args[0][-1], str(side))

    @patch("subprocess.call", return_value=0)
    @patch("subprocess.check_output")
    def test_shell_split_resolves_pane_without_client_environment(self, query, split):
        side = self.create("tui_side_chat", self.parent)
        agent = {"window_id": "target", "session": "other", "harness_id": "codex",
                 "agent_session_id": str(self.parent)}
        query.return_value = json.dumps({"agents": [agent]})
        env = dict(CODEX_HOME=str(self.sessions.parent), CODEX_MARKLESS_BIN="codex-markless",
                   CODEX_THREAD_ID=str(side))
        args = ["codex-markless", "--split"]
        with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", args):
            self.assertEqual(module["main"](), 0)
        query.assert_called_once_with(["tuios", "list-agents", "--all-sessions", "--json"])
        self.assertEqual(split.call_args_list[0].args[0],
                         ["tuios", "zoom-window", "-w", "target", "-s", "other", "--off"])
        command = split.call_args.args[0]
        self.assertEqual(command[:7], ["tuios", "split-window", "right", "-w", "target", "-s", "other"])
        self.assertEqual(command[-1], str(side))

        other = dict(agent, window_id="duplicate", session="test")
        query.return_value = json.dumps({"agents": [agent, other]})
        with self.assertRaisesRegex(ValueError, "found 2"):
            module["thread_pane"](self.sessions, side)

    @patch("subprocess.call", return_value=0)
    @patch("subprocess.check_output")
    def test_history_shortcut_without_hook(self, query, split):
        env = dict(CODEX_HOME=str(self.sessions.parent), TUIOS_ACTIVE_PANE_ID="pane",
                   TUIOS_SESSION="test", CODEX_MARKLESS_BIN="codex-markless",
                   CODEX_THREAD_ID="stale")
        args = ["codex-markless", "--active-pane", "--history"]
        with patch.dict(os.environ, env), patch.object(sys, "argv", args):
            self.assertEqual(module["main"](), 0)
        query.assert_not_called()
        self.assertEqual(split.call_args.args[0][-1], "--history")
        self.assertNotIn("--no-focus", split.call_args.args[0])

    @patch("subprocess.run")
    def test_resume_with_stale_startup_id(self, run):
        startup = self.create("user")
        question = event("UserMessage", "已恢复")
        side = self.create("tui_side_chat", self.parent, question)
        self.create("tui_side_chat", uuid4(), event("UserMessage", "其他目录"), cwd="/other")
        self.create("tui_side_chat", startup)
        select = module["select_for_thread"]
        with patch("os.isatty", return_value=False), patch("builtins.print"):
            self.assertIsNone(select(self.sessions, startup, False))
        run.assert_not_called()
        run.return_value = subprocess.CompletedProcess([], 0, f"{side}\t已恢复\n")
        self.assertEqual(select(self.sessions, startup, True), side)
        rows = run.call_args.kwargs["input"]
        self.assertEqual(len(rows.splitlines()), 1)
        self.assertIn(f"[主对话 {str(self.parent)[:13]}] 已恢复", rows)
        self.assertIn("同目录", run.call_args.args[0][-1])
        self.create("tui_side_chat", startup, event("UserMessage", "当前会话"))
        run.return_value = subprocess.CompletedProcess([], 130)
        self.assertIsNone(select(self.sessions, startup, True))
        self.assertNotIn("已恢复", run.call_args.kwargs["input"])
        self.assertIn("当前会话", run.call_args.kwargs["input"])

    @patch("subprocess.run")
    def test_select_or_cancel(self, run):
        a, b = uuid4(), uuid4()
        chats = [(2, a, "同名"), (1, b, "同名")]
        run.return_value = subprocess.CompletedProcess([], 0, f"{b}\t同名\n")
        self.assertEqual(module["choose_chat"](chats), b)
        self.assertTrue(run.call_args.kwargs["input"].startswith(str(a)))
        run.return_value = subprocess.CompletedProcess([], 130)
        self.assertIsNone(module["choose_chat"](chats))

    @patch("subprocess.call", return_value=0)
    @patch("subprocess.check_output")
    def test_main_shortcut_without_readable_hook_opens_history(self, query, split):
        env = dict(CODEX_HOME=str(self.sessions.parent), TUIOS_ACTIVE_PANE_ID="pane",
                   TUIOS_SESSION="test", CODEX_MARKLESS_BIN="codex-markless")
        for thread in (None, "", "invalid", str(uuid4()), str(self.parent)):
            agent = {"window_id": "pane", "harness_id": "codex", "agent_session_id": thread}
            query.return_value = json.dumps({"agents": [] if thread is None else [agent]})
            split.reset_mock()
            with self.subTest(thread=thread), patch.dict(os.environ, env, clear=True), \
                    patch.object(sys, "argv", ["codex-markless", "--active-pane"]):
                self.assertEqual(module["main"](), 0)
                split.assert_called_once()
                command = split.call_args.args[0]
                self.assertEqual(command[-1], "--history")
                self.assertNotIn("--no-focus", command)

    @patch("subprocess.call", return_value=0)
    @patch("subprocess.check_output")
    def test_shortcuts_from_side_chat(self, query, split):
        self.parent = self.create("user", data=event("UserMessage", "主对话"))
        side = self.create("tui_side_chat", self.parent)
        query.return_value = json.dumps({"agents": [
            {"window_id": "pane", "harness_id": "codex", "agent_session_id": str(side)}
        ]})
        env = dict(CODEX_HOME=str(self.sessions.parent), TUIOS_ACTIVE_PANE_ID="pane",
                   TUIOS_SESSION="test", CODEX_MARKLESS_BIN="codex-markless")
        for selector in (False, True):
            split.reset_mock()
            args = ["codex-markless", "--active-pane"]
            if selector:
                args.append("--side-chats")
            with patch.dict(os.environ, env), patch.object(sys, "argv", args):
                self.assertEqual(module["main"](), 0)
            command = split.call_args.args[0]
            self.assertEqual(command[-1], str(self.parent))
            self.assertEqual("--side-chats" in command, selector)
            self.assertEqual("--directory-fallback" in command, selector)
            self.assertEqual("--no-focus" in command, not selector)
            if selector:
                split.assert_called_once()
            else:
                self.assertEqual(split.call_args_list[0].args[0],
                                 ["tuios", "zoom-window", "-w", "pane", "-s", "test", "--off"])


class SyncTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "session.jsonl"
        self.reader = Rollout(self.path)
        self.output = io.StringIO()

    def read(self):
        self.reader.sync(self.output)
        return self.output.getvalue()

    def test_incremental(self):
        question = event("UserMessage", "你好")
        body = "中文\n\n```py\nprint(1)\n```\n\n$x$"
        answer = event("AgentMessage", body, "final_answer")
        cut = answer.index("中".encode()) + 1
        self.path.write_bytes(
            question + b'invalid\n' + event("CommandExecution", "private")
            + event("AgentMessage", "progress", "commentary")
            + answer.replace(b"event_msg", b"response_item") + answer[:cut]
        )
        self.assertEqual(self.read(), "# 提问\n\n你好\n\n")
        with self.path.open("ab") as stream:
            stream.write(answer[cut:])
        expected = f"# 提问\n\n你好\n\n---\n\n# Codex\n\n{body}\n\n"
        self.assertEqual(self.read(), expected)
        self.assertEqual(self.read(), expected)

    def test_reset(self):
        self.path.write_bytes(event("UserMessage", "old") * 10000)
        self.assertEqual(self.read().count("# 提问"), 10000)
        self.path.write_bytes(b"")
        self.assertEqual(self.read(), "")
        self.path.write_bytes(event("UserMessage", "old"))
        self.read()
        new = self.path.with_suffix(".new")
        new.write_bytes(event("UserMessage", "new"))
        new.replace(self.path)
        self.assertEqual(self.read(), "# 提问\n\nnew\n\n")


if __name__ == "__main__":
    unittest.main()
