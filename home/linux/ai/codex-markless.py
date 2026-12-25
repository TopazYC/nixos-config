"""Preview completed messages from one Codex rollout in Markless."""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time
from uuid import UUID


def parse_record(line):
    try:
        record = json.loads(line)
    except ValueError:
        return {}
    return record if isinstance(record, dict) else {}


def message(record):
    event = record.get("payload")
    if record.get("type") != "event_msg" or not isinstance(event, dict):
        return None
    item = event.get("item")
    if event.get("type") != "item_completed" or not isinstance(item, dict):
        return None
    if item.get("type") == "UserMessage":
        title, kind = "提问", "text"
    elif item.get("type") == "AgentMessage" and item.get("phase") == "final_answer":
        title, kind = "Codex", "Text"
    else:
        return None
    parts = item.get("content")
    if not isinstance(parts, list):
        return None
    body = "\n\n".join(
        part["text"] for part in parts
        if isinstance(part, dict) and part.get("type") == kind
        and isinstance(part.get("text"), str)
    )
    return (title, body) if body.strip() else None


def render(line):
    entry = message(parse_record(line))
    if not entry:
        return ""
    title, body = entry
    return f"# {title}\n\n{body}\n\n"


def rollout_path(sessions, thread):
    matches = list(sessions.rglob(f"rollout-*-{thread}.jsonl"))
    if len(matches) != 1:
        raise ValueError(f"expected one rollout for {thread}, found {len(matches)}")
    return matches[0]


def metadata(stream):
    record = parse_record(stream.readline())
    meta = record.get("payload")
    if record.get("type") != "session_meta" or not isinstance(meta, dict):
        raise ValueError("missing session metadata")
    return meta


def side_parent(meta):
    if meta.get("thread_source") == "tui_side_chat":
        return UUID(str(meta.get("forked_from_id")))
    return None


def main_thread(sessions, thread):
    with rollout_path(sessions, thread).open("rb") as stream:
        return side_parent(metadata(stream)) or thread


def chat_list(sessions, parent=None, *, directory=None):
    chats = []
    names = {}
    if parent is None:
        try:
            with (sessions.parent / "session_index.jsonl").open("rb") as index:
                for line in index:
                    row = parse_record(line)
                    if isinstance(row.get("id"), str) and isinstance(row.get("thread_name"), str):
                        names[row["id"]] = row["thread_name"]
        except FileNotFoundError:
            pass
    for path in sessions.rglob("rollout-*.jsonl"):
        try:
            with path.open("rb") as stream:
                meta = metadata(stream)
                owner = side_parent(meta)
                if parent is None:
                    if meta.get("thread_source") not in (None, "user") or isinstance(meta.get("source"), dict):
                        continue
                elif directory is None:
                    if owner != parent:
                        continue
                elif owner is None or owner == parent or meta.get("cwd") != directory:
                    continue
                thread = UUID(path.stem[-36:])
                title = ""
                last = 0
                for line in stream:
                    if not line.endswith(b"\n"):
                        break
                    record = parse_record(line)
                    entry = message(record)
                    if not entry:
                        continue
                    if not title and entry[0] == "提问":
                        title = entry[1]
                    try:
                        last = max(last, datetime.fromisoformat(record["timestamp"]).timestamp())
                    except (KeyError, TypeError, ValueError, OverflowError):
                        pass
                if title:
                    if parent is None:
                        project = Path(meta.get("cwd") or ".").name
                        title = f"[{project}] {names.get(str(thread)) or title}"
                    elif directory is not None:
                        title = f"[主对话 {str(owner)[:13]}] {title}"
                    title = "".join(c for c in " ".join(title.split()) if c.isprintable())[:160]
                    chats.append((last or path.stat().st_mtime, thread, title))
        except (OSError, ValueError):
            # Unrelated, incomplete or concurrently archived rollout.
            continue
    return sorted(chats, reverse=True)


def select_for_thread(sessions, parent, fallback):
    chats = chat_list(sessions, parent)
    if not chats and fallback:
        # A hook can still point at the startup thread after /resume.
        with rollout_path(sessions, parent).open("rb") as stream:
            directory = metadata(stream).get("cwd")
        if isinstance(directory, str) and directory:
            chats = chat_list(sessions, parent, directory=directory)
            if chats:
                return choose_chat(chats, header="窗格 ID 未匹配到侧聊 · 以下为同目录其他主对话")
    return choose_chat(chats, header=f"主对话 {parent}")


def choose_history(sessions):
    choice = choose_chat(chat_list(sessions), header="历史主对话", history=True)
    if not choice:
        return None
    key, thread = choice
    if key == "tab":
        return select_for_thread(sessions, thread, False)
    return thread


def choose_chat(chats, header="最近活动优先", history=False):
    if not chats:
        print("未找到可阅读的历史主对话。" if history else f"{header} 未找到包含提问的侧聊。")
        if os.isatty(0):
            input("按 Enter 返回")
        return None
    rows = [
        f"{thread}\t{datetime.fromtimestamp(last):%Y-%m-%d %H:%M:%S}  {title}"
        for last, thread, title in chats
    ]
    result = subprocess.run(
        ["fzf", "--no-sort", "--layout=reverse", "--delimiter=\t", "--with-nth=2..",
         *(["--expect=tab", "--prompt=历史 > "] if history else ["--prompt=侧聊 > "]),
         f"--header={header} · Enter 打开 · " + ("Tab 选侧聊 · " if history else "") + "Esc 返回"],
        input="\n".join(rows) + "\n", stdout=subprocess.PIPE, text=True,
        env={**os.environ, "FZF_DEFAULT_OPTS": "", "FZF_DEFAULT_OPTS_FILE": ""},
    )
    if result.returncode in (1, 130):
        return None
    result.check_returncode()
    if history:
        key, row = result.stdout.split("\n", 1)
        return key, UUID(row.split("\t", 1)[0])
    return UUID(result.stdout.split("\t", 1)[0])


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


def active_thread(session, pane):
    result = subprocess.check_output(["tuios", "list-agents", "-s", session, "--json"])
    matches = [
        agent.get("agent_session_id") for agent in json.loads(result)["agents"]
        if agent["window_id"].startswith(pane) and agent.get("harness_id") == "codex"
    ]
    if len(matches) != 1 or not matches[0]:
        raise ValueError("expected one Codex session in the active pane")
    return UUID(matches[0])


def active_main(sessions, session, pane):
    # Before the first hook or after /resume the id can be absent, stale,
    # or point to an empty startup rollout. Let the user choose in that case.
    try:
        thread = main_thread(sessions, active_thread(session, pane))
        with rollout_path(sessions, thread).open("rb") as stream:
            for line in stream:
                entry = message(parse_record(line))
                if entry and entry[0] == "提问":
                    return thread
    except (ValueError, FileNotFoundError):
        pass
    return None


def thread_pane(sessions, thread):
    result = subprocess.check_output(["tuios", "list-agents", "--all-sessions", "--json"])
    agents = [agent for agent in json.loads(result)["agents"] if agent.get("harness_id") == "codex"]
    matches = [agent for agent in agents if agent.get("agent_session_id") == str(thread)]
    if not matches:
        parent = main_thread(sessions, thread)
        matches = [agent for agent in agents if agent.get("agent_session_id") == str(parent)]
    if len(matches) != 1:
        raise ValueError(f"expected one tuios pane for Codex thread {thread}, found {len(matches)}")
    return matches[0]["window_id"], matches[0]["session"]


def main():
    parser = argparse.ArgumentParser(prog="codex-markless", description=__doc__)
    parser.add_argument("thread", nargs="?", type=UUID,
                        help="Codex thread UUID (default: CODEX_THREAD_ID)")
    parser.add_argument("--split", action="store_true", help="open a right-hand tuios pane")
    parser.add_argument("--active-pane", action="store_true",
                        help="split the focused Codex pane from a tuios command key")
    parser.add_argument("--side-chats", action="store_true",
                        help="pick a related side chat, most recently active first")
    parser.add_argument("--directory-fallback", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--history", action="store_true", help="browse saved main and side chats")
    args = parser.parse_args()
    pane = os.getenv("TUIOS_PANE_ID")
    session = os.getenv("TUIOS_SESSION")
    env_thread = os.getenv("CODEX_THREAD_ID") if not args.thread else None
    home = Path(os.getenv("CODEX_HOME") or Path.home() / ".codex").resolve()
    sessions = home / "sessions"
    if args.history and (args.thread or args.side_chats):
        parser.error("--history takes no thread or --side-chats")
    if args.active_pane:
        pane = os.getenv("TUIOS_ACTIVE_PANE_ID")
        if not pane or not session or args.thread:
            parser.error("--active-pane needs a tuios command key and no thread argument")
        if args.side_chats:
            args.thread = active_thread(session, pane)
        elif not args.history:
            args.thread = active_main(sessions, session, pane)
            args.history = args.thread is None
    elif not args.history and env_thread:
        try:
            args.thread = UUID(env_thread)
        except ValueError:
            parser.error("invalid CODEX_THREAD_ID")
    if not args.history and not args.thread:
        parser.error("pass a thread UUID or set CODEX_THREAD_ID")
    if args.side_chats:
        args.thread = main_thread(sessions, args.thread)
    if args.split or args.active_pane:
        if not pane and env_thread and not args.history:
            try:
                pane, session = thread_pane(sessions, args.thread)
            except (ValueError, subprocess.CalledProcessError) as error:
                parser.error(str(error))
        if not pane:
            parser.error("--split requires a tuios pane")
        if not args.history:
            rollout_path(sessions, args.thread)
        target = ["-w", pane, *(["-s", session] if session else [])]
        keep_focus = not (args.side_chats or args.history)
        if keep_focus:
            # With --no-focus tuios otherwise leaves the preview behind the zoom.
            subprocess.check_call(["tuios", "zoom-window", *target, "--off"],
                                  stdout=subprocess.DEVNULL)
        return subprocess.call([
            "tuios", "split-window", "right", *target,
            *(["--no-focus"] if keep_focus else []),
            "--", "env", f"CODEX_HOME={home}", os.environ["CODEX_MARKLESS_BIN"],
            *(["--side-chats"] if args.side_chats else []),
            *(["--directory-fallback"] if args.active_pane and args.side_chats else []),
            "--history" if args.history else str(args.thread),
        ])
    if args.history:
        args.thread = choose_history(sessions)
        if not args.thread:
            return 0
    elif args.side_chats:
        args.thread = select_for_thread(sessions, args.thread, args.directory_fallback)
        if not args.thread:
            return 0
    os.umask(0o077)
    return preview(rollout_path(sessions, args.thread), args.thread)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        raise SystemExit(f"codex-markless: {error}")
