"""Preview completed messages from one Codex rollout in Markless."""

import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import UUID


def render(line):
    try:
        record = json.loads(line)
    except (ValueError, UnicodeError):
        return ""
    if not isinstance(record, dict) or record.get("type") != "event_msg":
        return ""
    event = record.get("payload")
    if not isinstance(event, dict) or event.get("type") != "item_completed":
        return ""
    item = event.get("item")
    if not isinstance(item, dict):
        return ""
    if item.get("type") == "UserMessage":
        title, kind = "提问", "text"
    elif item.get("type") == "AgentMessage" and item.get("phase") == "final_answer":
        title, kind = "Codex", "Text"
    else:
        return ""
    parts = item.get("content")
    if not isinstance(parts, list):
        return ""
    body = "\n\n".join(
        part["text"] for part in parts
        if isinstance(part, dict) and part.get("type") == kind
        and isinstance(part.get("text"), str)
    )
    return f"# {title}\n\n{body}\n\n" if body.strip() else ""


class Rollout:
    def __init__(self, path):
        self.path = path
        self.identity = None
        self.offset = 0

    def sync(self, output):
        with self.path.open("rb") as source:
            stat = os.fstat(source.fileno())
            identity = stat.st_dev, stat.st_ino
            if identity != self.identity or stat.st_size < self.offset:
                self.identity = identity
                self.offset = 0
                output.seek(0)
                output.truncate()
            source.seek(self.offset)
            for line in source:
                # Retry an unfinished record on the next poll, even mid-UTF-8.
                if not line.endswith(b"\n"):
                    break
                self.offset += len(line)
                message = render(line)
                if message:
                    if output.tell():
                        output.write("---\n\n")
                    output.write(message)
            output.flush()


def preview(path, thread):
    rollout = Rollout(path)
    with tempfile.TemporaryDirectory(prefix="codex-markless-", dir=os.getenv("XDG_RUNTIME_DIR")) as tmp:
        document = Path(tmp) / f"{thread}.md"
        with document.open("x", encoding="utf-8", errors="replace") as output:
            rollout.sync(output)
            viewer = subprocess.Popen(["markless", "--watch", document])
            try:
                while viewer.poll() is None:
                    time.sleep(0.3)
                    rollout.sync(output)
                return viewer.returncode
            finally:
                if viewer.poll() is None:
                    viewer.terminate()
                    viewer.wait()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("thread", nargs="?", type=UUID, default=os.getenv("CODEX_THREAD_ID"),
                        help="Codex thread UUID (default: CODEX_THREAD_ID)")
    parser.add_argument("--split", action="store_true", help="open a right-hand tuios pane")
    args = parser.parse_args()
    if not args.thread:
        parser.error("pass a thread UUID or set CODEX_THREAD_ID")
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    matches = list((home / "sessions").glob(f"**/rollout-*-{args.thread}.jsonl"))
    if len(matches) != 1:
        parser.error(f"expected one rollout for {args.thread} in {home}/sessions, found {len(matches)}")
    if args.split:
        if not os.getenv("TUIOS_PANE_ID"):
            parser.error("--split requires a tuios pane")
        return subprocess.call([
            "tuios", "split-window", "right", "-w", os.environ["TUIOS_PANE_ID"],
            "--no-focus", "--", "env", f"CODEX_HOME={home}",
            os.environ["CODEX_MARKLESS_BIN"], str(args.thread),
        ])
    os.umask(0o077)
    return preview(matches[0], args.thread)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except OSError as error:
        raise SystemExit(f"codex-markless: {error}")
