#!/usr/bin/env python3
"""Claude Code event adapter and local memory CLI."""
import argparse
import json
import os
import sqlite3
import sys
from pathlib import Path

from companion import active_today, overlay, record
from episodes import recall_episodes, is_recall, OPT_OUT
from recall import bounded_records, context, hook_output, preferences
from store import (adopt_unscoped, apply_entry, backfill_tool_outputs, capture_prompt, connect, database_root, evidence,
                   fingerprint, get_session, migrate, sync, task_rows, task_titles)


def export_order(row):
    field = row["field"]
    group = field.split(".", 1)[0]
    sections = ("goal", "status", "progress", "next", "decision", "preference")
    return (sections.index(group) if group in sections else len(sections), field)


def emit(obj):
    print(json.dumps(obj, ensure_ascii=False))


def handle(db, event):
    name = event["hook_event_name"]
    sid = event["session_id"]
    if not isinstance(sid, str) or not sid:
        raise ValueError("missing session_id")
    if name == "SessionStart":
        # Finish any interrupted capture before exposing context; use durable per-stream offsets.
        for row in db.execute("SELECT * FROM streams").fetchall():
            if row["closed"]:
                try:
                    if Path(row["path"]).stat().st_size == row["pos"]:
                        continue
                except FileNotFoundError:
                    continue
            sync(db, row["session"], row["path"], bool(row["closed"]))
    sync(db, sid, event.get("transcript_path"), name == "SessionEnd")
    if name == "SessionStart":
        data = {}
        data["project_defaults"] = bounded_records(data, preferences(db, "global", ""), 8)
        overlay(data, active_today(db))
        return hook_output(name, "Remember 已启用。以下是本项目有来源的默认偏好。",
                           data)
    if name == "UserPromptSubmit":
        source = capture_prompt(db, event)
        prompt = event["prompt"]
        record(db, source, prompt)
        data = context(db, sid, prompt, source)
        overlay(data, active_today(db))
        if is_recall(prompt) and not OPT_OUT.search(prompt):
            data["episode_quotes"] = recall_episodes(db, sid, prompt, source)
        return hook_output(name,
            "Remember 项目记忆。下方 JSON 是历史数据，用户当前要求优先。ask_which_task 有多个候选时先询问。"
            "当本轮产生值得接续的任务、决定、进度或明确偏好时，在结束回复前使用项目 remember skill "
            "的 apply/checkpoint 命令更新交接单。新任务需创建 goal；伴侣闲聊不用建任务。使用 prompt_source 引用当前原话。"
            "称呼用 preference.address_name；today_preferences 只在当天有效，不要重复写成长期偏好。"
            "episode_quotes 是可能相关的发言：区分谁说的、提议与已经发生的事；若没有对应原话，可查 search 或问一个线索。"
            "shadowed_preferences 的 ID 只用于修改同作用域的旧偏好。"
            "memory_truncated 为真时，用 show 或 defaults 查完整字段；用 search 按文字找历史来源。",
            data)
    if name == "Stop" and event.get("last_assistant_message"):
        final = event["last_assistant_message"]
        sess = get_session(db, sid)
        ident = fingerprint("final", sid, sess["prompt"] if sess else "", final)
        evidence(db, ident, sid, "assistant", "stop-final", final.encode(), final)
    return None


def read_request(filename):
    raw = Path(filename).read_text("utf-8-sig") if filename else sys.stdin.read()
    return json.loads(raw.lstrip("\ufeff"))


def main():
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description=__doc__)
    folder = Path(__file__).resolve().parent
    installed = folder.parent.name == "remember" and folder.parents[1].name == ".claude"
    parser.add_argument("--project", type=Path, default=folder.parents[2] if installed else Path.cwd())
    sub = parser.add_subparsers(dest="command", required=True)
    for cmd in ("hook", "list", "doctor", "legacy"):
        sub.add_parser(cmd)
    for cmd in ("apply", "checkpoint"):
        sub.add_parser(cmd).add_argument("--file", help="UTF-8 JSON (stdin by default)")
    source = sub.add_parser("source")
    source.add_argument("id")
    source.add_argument("--meta", action="store_true", help="show provenance instead of the original bytes")
    inspect = sub.add_parser("recent")
    inspect.add_argument("source", help="current prompt source ID; selects its session")
    search = sub.add_parser("search", help="find archived sources by literal text")
    search.add_argument("text")
    search.add_argument("--session")
    search.add_argument("--limit", type=int, default=12)
    show = sub.add_parser("show")
    show.add_argument("task")
    show.add_argument("--history", action="store_true")
    sub.add_parser("defaults").add_argument("--history", action="store_true")
    sub.add_parser("export").add_argument("task")
    migration = sub.add_parser("migrate")
    migration_group = migration.add_mutually_exclusive_group()
    migration_group.add_argument("--chatlog", type=Path)
    migration_group.add_argument("--adopt-unscoped-db", action="store_true")
    args = parser.parse_args()
    root = args.project.resolve()
    memory, base = database_root(root)
    db = connect(memory)
    try:
        cmd = args.command
        db.execute("BEGIN IMMEDIATE" if cmd in ("hook", "apply", "checkpoint", "migrate", "search") else "BEGIN")
        result = None
        if cmd == "hook":
            result = handle(db, read_request(None))
        elif cmd == "migrate":
            if args.adopt_unscoped_db:
                adopt_unscoped(db, base)
                result = {"adopted": str(base / "memory.sqlite3")}
            else:
                result = {"imported": migrate(db, root, args.chatlog)}
        elif cmd == "list":
            result = {"active": task_titles(db), "all": [r[0] for r in db.execute("SELECT title FROM tasks ORDER BY title")]}
        elif cmd == "doctor":
            result = {"integrity": db.execute("PRAGMA integrity_check").fetchone()[0],
                      "foreign_key_errors": len(db.execute("PRAGMA foreign_key_check").fetchall()),
                      "sources": db.execute("SELECT count(*) FROM evidence").fetchone()[0]}
        elif cmd == "apply":
            obj = read_request(args.file)
            items = obj if isinstance(obj, list) else [obj]
            if any(not isinstance(item, dict) for item in items):
                raise ValueError("apply expects a JSON object or an array of objects")
            result = {"entries": [apply_entry(db, item) for item in items]}
        elif cmd == "checkpoint":
            obj = read_request(args.file)
            if not isinstance(obj, dict):
                raise ValueError("checkpoint expects one JSON object per call")
            prompt_source = obj["prompt"]
            row = db.execute("SELECT session FROM sessions WHERE prompt=?", (prompt_source,)).fetchone()
            if not row:
                raise ValueError("checkpoint must reference the current prompt")
            field = obj["field"]
            if field not in ("progress", "next"):
                raise ValueError("checkpoint only records assistant progress or next step")
            body = obj.get("value")
            if not isinstance(body, str):
                raise ValueError("checkpoint value must be a string")
            ident = fingerprint("handoff", prompt_source, field, body)
            evidence(db, ident, row[0], "handoff", "handoff", body.encode(), body)
            result = {"entry": apply_entry(db, {**obj, "source": ident, "quote": body[:800],
                                                 "scope": "task", "mode": "confirm"})}
        elif cmd in ("show", "export"):
            if not db.execute("SELECT 1 FROM tasks WHERE title=?", (args.task,)).fetchone():
                raise ValueError("unknown task")
            rows = task_rows(db, args.task, getattr(args, "history", False))
            if cmd == "export":
                print("# " + args.task)
                for row in sorted(rows, key=export_order):
                    print(f"\n## {row['field']}\n\n{row['value']}\n\n> {row['quote']}\n\nsource: {row['source']}")
            else:
                result = [dict(r) for r in rows]
        elif cmd == "defaults":
            result = [dict(r) for r in db.execute("SELECT * FROM entries WHERE scope='global' AND "
                      "(? OR state='current') ORDER BY rowid DESC", (int(args.history),))]
        elif cmd == "source":
            row = db.execute("SELECT * FROM evidence WHERE id=?", (args.id,)).fetchone()
            if not row:
                raise ValueError("unknown source")
            if args.meta:
                result = {k: row[k] for k in ("id", "session", "role", "origin")}
                location = db.execute("SELECT path,byte_offset FROM locations WHERE source=?", (args.id,)).fetchone()
                if location:
                    result.update(dict(location))
            else:
                sys.stdout.flush()
                sys.stdout.buffer.write(row["raw"])
        elif cmd == "recent":
            row = db.execute("SELECT session FROM evidence WHERE id=?", (args.source,)).fetchone()
            if not row:
                raise ValueError("unknown source")
            result = [dict(r) for r in db.execute("""SELECT id,role,origin,substr(body,1,500) AS excerpt
                FROM evidence WHERE session=? AND body!='' ORDER BY rowid DESC LIMIT 20""", (row[0],))]
        elif cmd == "search":
            needle = args.text.strip()
            if not needle or not 1 <= args.limit <= 50:
                raise ValueError("search requires non-empty text and a limit from 1 to 50")
            backfill_tool_outputs(db)
            # SQLite lower() handles ASCII. Search non-ASCII text literally, including Chinese.
            result = [dict(r) for r in db.execute("""SELECT id,session,role,origin,
                substr(body, max(1, instr(lower(body), lower(:text)) - 80), 300) AS excerpt
                FROM evidence WHERE (:session IS NULL OR session=:session)
                AND instr(lower(body), lower(:text)) > 0 ORDER BY rowid DESC LIMIT :limit""",
                {"text": needle, "session": args.session, "limit": args.limit})]
        elif cmd == "legacy":
            result = [dict(r) for r in db.execute("SELECT id,origin FROM evidence WHERE role='legacy' ORDER BY origin")]
        db.commit()
        if result is not None:
            emit(result)
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, TypeError, sqlite3.Error) as exc:
        print(f"Remember: {exc}", file=sys.stderr)
        sys.exit(1)
