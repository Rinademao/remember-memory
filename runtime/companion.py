"""Small, source-backed companion preferences with explicit lifetime."""
from datetime import date
import re

from store import apply_entry


NAME = "preference.address_name"
# An unquoted “叫我” can introduce an action (“以后叫我起床”). Only consume
# unmistakable address forms here. Other expressions go through the normal skill.
ADDRESS = re.compile(
    r"(以后|今后|从现在起|今天|这次)[，,\s]*(?:就|请)?(?:叫我|称呼我)"
    r"(?:「([^「」\n]{1,24})」|“([^“”\n]{1,24})”|"
    r"(阿[\u4e00-\u9fff]{1,2}?|[A-Za-z][A-Za-z0-9_-]{0,19}))(?:吧)?[。！!]?")
QUIET = re.compile(r"今天(?:我)?(?:先)?(?:不想聊|别聊|不要聊|不想谈|别提)([^，。！？；、,;!?\n]{1,32})[。！!]?")
STOP_NAME = re.compile(r"(?:以后|今后)?(?:别再叫我|不要再叫我|别叫我|不要叫我)(.{1,32}?)了?[。！!]?")
REOPEN = re.compile(r"(?:现在|今天)(?:我们)?可以(?:聊|谈)(.{1,32}?)了[。！!]?")


def daily_table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS day_preferences(
        source TEXT PRIMARY KEY REFERENCES evidence(id), day TEXT NOT NULL,
        field TEXT NOT NULL, value TEXT NOT NULL)""")
    db.execute("CREATE INDEX IF NOT EXISTS day_preferences_day ON day_preferences(day)")


def record(db, source, prompt, today=None):
    text = prompt.strip()
    reopen = REOPEN.fullmatch(text)
    if reopen:
        daily_table(db)
        db.execute("DELETE FROM day_preferences WHERE day=? AND field='preference.pause_topic' AND value=?",
                   ((today or date.today()).isoformat(), reopen[1]))
        return
    stop_name = STOP_NAME.fullmatch(text)
    if stop_name:
        old_name = stop_name[1].strip("「」“”")
        daily_table(db)
        db.execute("DELETE FROM day_preferences WHERE day=? AND field=? AND value=?",
                   ((today or date.today()).isoformat(), NAME, old_name))
        prior = db.execute("""SELECT id FROM entries WHERE scope='global' AND owner='' AND field=?
                              AND state='current' AND value=?""", (NAME, old_name)).fetchone()
        if prior:
            apply_entry(db, dict(source=source, quote=text, field=NAME, scope="global",
                                 mode="retract", previous=prior[0]))
        return
    name = ADDRESS.fullmatch(text)
    quiet = QUIET.fullmatch(text)
    if name:
        period = name[1]
        value = next(s for s in name.groups()[1:] if s)
        field = NAME
    elif quiet:
        period, field, value = "今天", "preference.pause_topic", quiet[1]
    else:
        return
    if period == "今天":
        daily_table(db)
        db.execute("INSERT OR IGNORE INTO day_preferences VALUES(?,?,?,?)",
                   (source, (today or date.today()).isoformat(), field, value))
        return
    scope = "turn" if period == "这次" else "global"
    owner = source if scope == "turn" else ""
    if db.execute("SELECT 1 FROM entries WHERE source=? AND scope=? AND field=?",
                  (source, scope, field)).fetchone():
        return
    prior = db.execute("SELECT id FROM entries WHERE scope=? AND owner=? AND field=? AND state='current'",
                       (scope, owner, field)).fetchone()
    apply_entry(db, dict(source=source, quote=text, field=field, scope=scope,
                         value=value, previous=prior[0] if prior else None))


def active_today(db, today=None):
    daily_table(db)
    rows = db.execute("""SELECT field,value,source FROM day_preferences
                         WHERE day=? ORDER BY rowid DESC""", ((today or date.today()).isoformat(),))
    result = []
    seen = set()
    for row in rows:
        key = row["field"], row["value"] if row["field"] == "preference.pause_topic" else ""
        if key not in seen:
            result.append(dict(row))
            seen.add(key)
        if len(result) == 8:
            break
    return result


def overlay(data, today):
    turn = {row["field"] for row in data.get("turn_preferences", [])}
    active = [row for row in today if row["field"] not in turn]
    if active:
        fields = {row["field"] for row in active}
        for key in ("handoff", "project_defaults"):
            if key in data:
                data[key] = [row for row in data[key] if row["field"] not in fields]
        data["today_preferences"] = active
