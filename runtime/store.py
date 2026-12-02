"""SQLite journal, provenance and versioned task memory. All writes run in caller transactions."""
import hashlib
import json
import os
import re
import sqlite3
import uuid
from pathlib import Path


def fingerprint(*parts):
    h = hashlib.sha256()
    for part in parts:
        data = part if isinstance(part, bytes) else str(part).encode()
        h.update(len(data).to_bytes(8, "big") + data)
    return h.hexdigest()[:32]


def database_root(project, custom=None):
    if custom is None:
        custom = os.getenv("REMEMBER_DB_DIR")
        manifest = project / ".claude/remember/installed.json"
        if not custom and manifest.is_file():
            custom = json.loads(manifest.read_text("utf-8-sig")).get("database_root")
    if not custom:
        return project / ".claude/memory/remember-v2", None
    base = (project / Path(custom).expanduser()).resolve()
    project_key = fingerprint(os.path.normcase(str(project.resolve())))
    return base / project_key, base


def connect(root):
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "memory.sqlite3", timeout=15, uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS evidence(
      id TEXT PRIMARY KEY, session TEXT NOT NULL, role TEXT NOT NULL,
      origin TEXT NOT NULL, raw BLOB NOT NULL, body TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS streams(
      session TEXT NOT NULL, path TEXT NOT NULL, pos INTEGER NOT NULL,
      anchor TEXT NOT NULL, closed INTEGER NOT NULL, PRIMARY KEY(session,path));
    CREATE TABLE IF NOT EXISTS locations(
      source TEXT PRIMARY KEY REFERENCES evidence(id), path TEXT NOT NULL, byte_offset INTEGER NOT NULL);
    CREATE TABLE IF NOT EXISTS sessions(session TEXT PRIMARY KEY, prompt TEXT, task TEXT);
    CREATE TABLE IF NOT EXISTS tasks(title TEXT PRIMARY KEY);
    CREATE TABLE IF NOT EXISTS entries(
      id TEXT PRIMARY KEY, scope TEXT NOT NULL, owner TEXT NOT NULL, field TEXT NOT NULL,
      value TEXT NOT NULL, state TEXT NOT NULL, source TEXT NOT NULL REFERENCES evidence(id),
      quote TEXT NOT NULL, previous TEXT REFERENCES entries(id));
    CREATE UNIQUE INDEX IF NOT EXISTS one_current ON entries(scope,owner,field)
      WHERE state='current';
    CREATE INDEX IF NOT EXISTS by_source_session ON evidence(session,origin);
    """)
    return db


def adopt_unscoped(db, base):
    if base is None or not (base / "memory.sqlite3").is_file():
        raise ValueError("no old unscoped database in the configured custom directory")
    if db.execute("SELECT 1 FROM evidence WHERE role!='legacy' LIMIT 1").fetchone():
        raise ValueError("adopt before recording new v2 memory in this project")
    db.execute("ATTACH DATABASE ? AS old_memory", ((base / "memory.sqlite3").as_uri() + "?mode=ro",))
    tables = ("evidence", "streams", "locations", "sessions", "tasks", "entries")
    existing = {r[0] for r in db.execute("SELECT name FROM old_memory.sqlite_master WHERE type='table'")}
    if not {"evidence", "entries"}.issubset(existing):
        raise ValueError("old database is not a Remember database")
    db.execute("PRAGMA defer_foreign_keys=ON")
    for table in tables:
        if table in existing:
            conflict = "OR IGNORE " if table == "evidence" else ""
            db.execute(f"INSERT {conflict}INTO main.{table} SELECT * FROM old_memory.{table} ORDER BY rowid")


def evidence(db, ident, session, role, origin, raw, body):
    db.execute("INSERT OR IGNORE INTO evidence VALUES(?,?,?,?,?,?)",
               (ident, session, role, origin, raw, body))
    return ident


def tool_output_text(content):
    """Claude transcripts wrap tool results in user-role records; ignore binary blocks."""
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if not isinstance(block, dict) or block.get("type") != "tool_result":
            continue
        value = block.get("content")
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(b["text"] for b in value if isinstance(b, dict)
                         and b.get("type") == "text" and isinstance(b.get("text"), str))
    return "\n".join(parts)


def index_tool_output(db, ident, session, raw, parent_body, tool_text, meta=False):
    role = "context" if meta else "tool"
    if not parent_body:
        db.execute("UPDATE evidence SET body=?, role=? WHERE id=?", (tool_text, role, ident))
        return
    # Mixed records keep their user text separate. Both IDs trace to the original JSONL line.
    part = fingerprint("tool-result", ident)
    evidence(db, part, session, role, "tool-result", raw, tool_text)
    db.execute("""INSERT OR IGNORE INTO locations SELECT ?,path,byte_offset
                  FROM locations WHERE source=?""", (part, ident))


def backfill_tool_outputs(db):
    """Index old transcripts on first search; an adoption can add old rows later."""
    db.execute("CREATE TABLE IF NOT EXISTS tool_index (singleton INTEGER PRIMARY KEY, highwater INTEGER)")
    since = db.execute("SELECT COALESCE(MAX(highwater),0) FROM tool_index").fetchone()[0]
    end = db.execute("SELECT COALESCE(MAX(rowid),0) FROM evidence").fetchone()[0]
    if since >= end:
        return
    for row in db.execute("""SELECT * FROM evidence WHERE rowid>? AND rowid<=? AND origin='jsonl'
                           AND role!='tool' AND instr(raw,cast('"tool_result"' AS BLOB))>0""", (since,end)):
        try:
            obj = json.loads(row["raw"])
        except (ValueError, UnicodeError):
            continue
        msg = obj.get("message") if isinstance(obj, dict) else None
        if isinstance(msg, dict):
            content = msg.get("content")
            tool_text = tool_output_text(content)
            if tool_text:
                parent_body = "\n".join(b["text"] for b in content if isinstance(b, dict)
                                        and b.get("type") == "text" and isinstance(b.get("text"), str))
                index_tool_output(db, row["id"], row["session"], row["raw"], parent_body, tool_text,
                                  bool(obj.get("isMeta") or obj.get("isSidechain")))
    db.execute("INSERT OR REPLACE INTO tool_index VALUES(1,?)", (end,))


def sync(db, session, path, closed=False):
    """Advance only across complete records. Preserve original bytes, including invalid full lines."""
    if not path or not Path(path).is_file():
        return
    path = str(Path(path).resolve())
    row = db.execute("SELECT * FROM streams WHERE session=? AND path=?", (session, path)).fetchone()
    pos = row["pos"] if row else 0
    with open(path, "rb") as src:
        def anchor(at):
            src.seek(max(0, at - 256))
            return fingerprint(src.read(min(256, at)))

        if row and (os.fstat(src.fileno()).st_size < pos or anchor(pos) != row["anchor"]):
            pos = 0
        src.seek(pos)
        while True:
            raw = src.readline()
            if not raw:
                break
            complete = raw.endswith(b"\n")
            if not complete and not closed:
                break
            try:
                obj = json.loads(raw)
            except (ValueError, UnicodeError):
                if not complete:
                    break
                obj = {}
            obj = obj if isinstance(obj, dict) else {}
            msg = obj.get("message")
            msg = msg if isinstance(msg, dict) else {}
            content = msg.get("content", "")
            tool_text = tool_output_text(content)
            if isinstance(content, list):
                content = "\n".join(b["text"] for b in content if isinstance(b, dict)
                                    and isinstance(b.get("text"), str) and b.get("type") == "text")
            role = str(msg.get("role") or obj.get("type") or "record")
            if obj.get("isMeta") or obj.get("isSidechain"):
                role = "context"
            ident = fingerprint("jsonl", session, path, pos, raw)
            evidence(db, ident, session, role, "jsonl", raw, content if isinstance(content, str) else "")
            db.execute("INSERT OR IGNORE INTO locations VALUES(?,?,?)", (ident, path, pos))
            if tool_text:
                index_tool_output(db, ident, session, raw, content, tool_text, role == "context")
            pos += len(raw)
        end_anchor = anchor(pos)
        unfinished = os.fstat(src.fileno()).st_size > pos
    db.execute("INSERT OR REPLACE INTO streams VALUES(?,?,?,?,?)",
               (session, path, pos, end_anchor, int(closed and not unfinished)))


def get_session(db, session):
    return db.execute("SELECT * FROM sessions WHERE session=?", (session,)).fetchone()


def capture_prompt(db, event):
    session, prompt = event["session_id"], event["prompt"]
    if not isinstance(prompt, str):
        raise ValueError("prompt must be a string")
    event_id = event.get("prompt_id") or uuid.uuid4().hex
    ident = fingerprint("prompt", session, event_id, prompt)
    evidence(db, ident, session, "user", "prompt", prompt.encode(), prompt)
    db.execute("""INSERT INTO sessions(session,prompt) VALUES(?,?)
                  ON CONFLICT(session) DO UPDATE SET prompt=excluded.prompt""", (session, ident))
    return ident


def clean(obj, key, maximum):
    item = obj.get(key)
    if not isinstance(item, str) or not item.strip() or len(item) > maximum:
        raise ValueError(f"{key} must contain 1–{maximum} characters")
    return item.strip()


TURN_ONLY = re.compile(
    r"(?:仅限|只限|就|仅|只)?(?:这一次|这次|这条(?:回复|消息|回答)|这轮|本次|本条(?:回复|消息)|本轮|今天|今晚|暂时|眼下)"
    r"|\b(?:this (?:one|time|reply|message|turn)|just for (?:today|now)|today|tonight)\b", re.I)
DURABLE = re.compile(r"从今(?:天|晚)?(?:起|开始)|今天(?:起|开始)|(?:以后|今后|往后|从此)|\b(?:from now on|going forward)\b", re.I)
CLAUSE = re.compile(r"[^，,。；;！？!?\n]+")


def temporary_preference(source_body, quote, value):
    """Check the surrounding clause so quoting only the value cannot discard its time limit."""
    start = 0
    while True:
        at = source_body.find(quote, start)
        if at < 0:
            return False
        for match in CLAUSE.finditer(source_body):
            if match.end() <= at or match.start() >= at + len(quote):
                continue
            clause = match.group()
            # A standalone time prefix can be set off by a comma ("只限今天，不聊工作").
            prefix = source_body[:match.start()].rstrip()
            if prefix.endswith(("，", ",")):
                prior = list(CLAUSE.finditer(prefix))
                if prior and TURN_ONLY.fullmatch(prior[-1].group().strip()):
                    clause = prior[-1].group() + clause
            if value in clause and TURN_ONLY.search(clause) and not DURABLE.search(clause):
                return True
        start = at + len(quote)


def apply_entry(db, obj):
    scope = clean(obj, "scope", 12)
    if scope not in ("task", "global", "turn"):
        raise ValueError("scope must be task, global or turn")
    field = clean(obj, "field", 80)
    if not (field in ("goal", "progress", "next", "status") or
            (field.startswith(("decision.", "preference.")) and field.split(".", 1)[1].strip())):
        raise ValueError("unknown field")
    if scope != "task" and not field.startswith("preference."):
        raise ValueError("global and turn scope only accept preference.*")
    source = clean(obj, "source", 64)
    src = db.execute("SELECT * FROM evidence WHERE id=?", (source,)).fetchone()
    quote = clean(obj, "quote", 800)
    if not src or quote not in src["body"]:
        raise ValueError("quote must be an exact excerpt of the cited evidence")
    mode = obj.get("mode", "confirm")
    if mode not in ("confirm", "propose", "retract"):
        raise ValueError("invalid mode")
    if src["role"] != "user" and (src["role"] not in ("assistant", "handoff") or
            (mode != "propose" and field not in ("progress", "next"))):
        raise ValueError("this update requires a user source")
    owner = ""
    if scope == "task":
        owner = clean(obj, "task", 100)
        if "\n" in owner or "\r" in owner:
            raise ValueError("task title must fit on one line")
    if scope == "turn":
        session = get_session(db, src["session"])
        if not session or source != session["prompt"]:
            raise ValueError("turn scope requires this session's current prompt")
        owner = source
    value = "" if mode == "retract" else clean(obj, "value", 1200)
    user_owned = field.startswith(("preference.", "decision."))
    if mode == "confirm" and user_owned and value not in quote:
        raise ValueError("confirmed decisions and preferences must use words from the cited quote; use propose for an inference")
    if mode == "confirm" and scope != "turn" and field.startswith("preference.") and temporary_preference(
            src["body"], quote, value):
        raise ValueError("this preference is limited to the current context; use turn scope")
    if mode == "retract" and user_owned:
        current_prompt = get_session(db, src["session"])
        if src["origin"] != "prompt" or not current_prompt or current_prompt["prompt"] != source:
            raise ValueError("retraction requires the current user prompt as evidence")
    if field == "status" and mode != "retract" and value not in ("active", "done"):
        raise ValueError("status must be active or done")
    previous = obj.get("previous")
    ident = fingerprint(scope, owner, field, value, mode, source, quote, previous or "")
    if db.execute("SELECT 1 FROM entries WHERE id=?", (ident,)).fetchone():
        return ident
    current = db.execute("""SELECT id FROM entries WHERE scope=? AND owner=? AND field=?
                            AND state='current'""", (scope, owner, field)).fetchone()
    if mode != "propose" and (current["id"] if current else None) != previous:
        raise ValueError("stale update: inspect the current field and supply its id as previous")
    if mode == "retract" and not current:
        raise ValueError("field has no current value")
    if owner and scope == "task":
        db.execute("INSERT OR IGNORE INTO tasks VALUES(?)", (owner,))
    if current and mode != "propose":
        db.execute("UPDATE entries SET state='superseded' WHERE id=?", (previous,))
    state = {"propose": "proposed", "confirm": "current", "retract": "retracted"}[mode]
    db.execute("INSERT INTO entries VALUES(?,?,?,?,?,?,?,?,?)",
               (ident, scope, owner, field, value, state, source, quote, previous))
    if scope == "task" and mode == "confirm" and src["origin"] in ("prompt", "handoff"):
        db.execute("UPDATE sessions SET task=? WHERE session=? AND prompt=?",
                   (owner, src["session"], source if src["origin"] == "prompt" else obj.get("prompt")))
    return ident


def task_rows(db, title, history=False):
    condition = "" if history else " AND state='current'"
    return db.execute("""SELECT e.*, s.role AS source_role FROM entries e
                         JOIN evidence s ON s.id=e.source WHERE scope='task' AND owner=?""" + condition +
                      " ORDER BY e.rowid DESC", (title,)).fetchall()


def task_titles(db):
    return [r[0] for r in db.execute("""SELECT t.title FROM tasks t
      WHERE EXISTS(SELECT 1 FROM entries e WHERE e.owner=t.title AND e.scope='task' AND e.state='current')
      AND NOT EXISTS(SELECT 1 FROM entries e WHERE e.owner=t.title AND e.scope='task'
      AND e.field='status' AND e.state='current' AND e.value='done') ORDER BY t.title""")]


def migrate(db, project, old_root=None):
    config_file = project / ".claude/scripts/remember.config.json"
    cfg = json.loads(config_file.read_text("utf-8-sig")) if config_file.is_file() else {}
    base = project / ".claude/memory"
    logs = Path(old_root or os.getenv("REMEMBER_CHATLOG_ROOT") or cfg.get("chatlogRoot") or base / "chatlog")
    atoms = Path(os.getenv("REMEMBER_ATOMS_FILE") or cfg.get("atomsFile") or logs.parent / "atoms/atoms.md")
    paths = set(logs.glob("????????/*.md")) | {logs / "_pending.md", atoms}
    added = 0
    for p in sorted(paths):
        if p.is_file():
            raw = p.read_bytes()
            full = str(p.resolve())
            ident = fingerprint("legacy", full, raw)
            before = db.total_changes
            evidence(db, ident, "v1", "legacy", full, raw, raw.decode("utf-8-sig", errors="replace"))
            added += db.total_changes - before
    return added
