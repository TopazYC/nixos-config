import io
import json
from pathlib import Path
import runpy
import tempfile
import unittest

Rollout = runpy.run_path(str(Path(__file__).with_name("codex-markless.py")))["Rollout"]


def event(role, text, phase=None):
    kind = "text" if role == "UserMessage" else "Text"
    item = {"type": role, "phase": phase, "content": [{"type": kind, "text": text}]}
    record = {"type": "event_msg", "payload": {"type": "item_completed", "item": item}}
    return (json.dumps(record, ensure_ascii=False) + "\n").encode()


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
