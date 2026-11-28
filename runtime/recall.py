"""Bounded, deterministic routing. Memories are presented as quoted historical data."""
import json
import re
import unicodedata

from store import get_session, task_rows, task_titles


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    words = set(re.findall(r"[a-z0-9]+", text))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(run[i:i+2] for i in range(len(run) - 1))
    return words


def route(db, session, prompt):
    titles = task_titles(db)
    text = normalize(prompt)
    exact = [t for t in titles if normalize(t) and normalize(t) in text]
    if exact:
        return exact
    tokens = terms(prompt)
    matches = []
    for title in titles:
        title_terms = terms(title)
        overlap = len(title_terms & tokens)
        if overlap >= 2 and overlap / len(title_terms) >= 0.5:
            matches.append(title)
    if matches:
        return matches
    prior = get_session(db, session)
    bound = prior["task"] if prior else None
    new_topic = bool(re.search(r"另[一外]|新任务|换个|new (task|topic)", prompt, re.I))
    # An explicit new subject must not fall back to the previous task.
    bare_continuation = bool(re.fullmatch(r"(请|我们)?(继续|接着|恢复)(吧|做|上次的事|上次|上回)?|"
                                          r"(please)?(continue|resume)(please)?|上次做到哪[了里]?|下一步呢?", text))
    if new_topic:
        return []
    if bound in titles and (bare_continuation or re.search(
            r"^(这次|这里|这个|上面|改成|改为|把它|下一步|刚才|那就|this time|instead|change it)", prompt, re.I)):
        return [bound]
    if bare_continuation:
        return titles
    return []


def compact(row):
    return {"field": row["field"], "value": row["value"][:450],
            "id": row["id"], "source": row["source"], "source_role": row["source_role"]}


def preferences(db, scope, owner):
    return db.execute("""SELECT e.*, s.role AS source_role FROM entries e JOIN evidence s ON s.id=e.source
                         WHERE scope=? AND owner=? AND state='current'
                         ORDER BY e.rowid DESC LIMIT 20""", (scope, owner)).fetchall()


def context(db, session, prompt, source):
    candidates = route(db, session, prompt)
    title = candidates[0] if len(candidates) == 1 else None
    db.execute("UPDATE sessions SET task=? WHERE session=?", (title, session))
    data = {"prompt_source": source, "matched_task": title}
    overridden = set()
    if title:
        rows = sorted(task_rows(db, title), key=lambda r: r["field"] not in ("goal", "progress", "next"))
        data["handoff"] = [compact(r) for r in rows[:12]]
        overridden.update(r["field"] for r in rows)
    elif candidates:
        data["ask_which_task"] = candidates[:8]
    overrides = preferences(db, "turn", source)
    data["turn_preferences"] = [compact(r) for r in overrides]
    overridden.update(r["field"] for r in overrides)
    if title:
        data["handoff"] = [r for r in data["handoff"] if r["field"] not in {x["field"] for x in overrides}]
    data["project_defaults"] = [compact(r) for r in preferences(db, "global", "") if r["field"] not in overridden][:8]
    return data


def hook_output(event_name, instruction, data):
    # Bound structured records before serialization so the JSON stays valid.
    while len(json.dumps(data, ensure_ascii=False)) > 7000:
        lists = [v for v in data.values() if isinstance(v, list) and v]
        if not lists:
            break
        max(lists, key=lambda x: len(json.dumps(x, ensure_ascii=False))).pop()
    return {"hookSpecificOutput": {"hookEventName": event_name,
            "additionalContext": instruction + "\n" + json.dumps(data, ensure_ascii=False)}}
