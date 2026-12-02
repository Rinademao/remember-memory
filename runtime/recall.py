"""Bounded, deterministic routing. Memories are presented as quoted historical data."""
import json
import re
import unicodedata
from collections import Counter
from math import log

from store import get_session, task_rows, task_titles

NEGATED_ACTION = re.compile(
    r"(?:不要|先不|别|不想|不再|暂不|不用)\s*(?:再|去)?\s*(?:继续|接着|做|推进|恢复|看|管|聊|谈|提)|"
    r"(?:暂缓|暂停|搁置|放一放|放一边|先放下)|\b(?:don't|do not)\s+(?:continue|resume|work on)\b", re.I)

# Field matches can come from ordinary words in prose. Use them only when the
# user is asking about work; companion chat often mentions the same subjects.
WORK_CUE = re.compile(
    r"继续|接着|进度|进展|任务|下一步|做到哪|到哪了|准备好了吗|做完了吗|"
    r"\b(?:continue|resume|progress|next step|status of)\b", re.I)
ROUTING_FILLER = re.compile(
    r"那件事|这件事|上次|之前|帮我|我们|怎么|怎么样|什么|一下|那个|这个|了吗|"
    r"\b(?:the|a|an|on|is|what|my|our|of)\b", re.I)


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def terms(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    words = set(re.findall(r"[a-z0-9]+", text))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        words.update(run[i:i+2] for i in range(len(run) - 1))
    return words


def exact_titles(titles, prompt, text):
    folded = unicodedata.normalize("NFKC", prompt).casefold()
    offsets = [i for i, char in enumerate(folded) if char.isalnum()]
    short_words = {match.span() for match in re.finditer(r"(?<![a-z0-9])[a-z0-9]{1,3}(?![a-z0-9])", folded)}
    mentions = []
    for title in titles:
        key = normalize(title)
        if not key:
            continue
        for match in re.finditer(re.escape(key), text):
            start, end = match.span()
            if key.isascii() and len(key) <= 3 and (offsets[start], offsets[end - 1] + 1) not in short_words:
                continue
            mentions.append((start, end, title))

    # A longer title masks only the mentions it encloses. Separate mentions still count.
    matched = set()
    outer = (-1, -1)
    for start, end, title in sorted(mentions, key=lambda m: (m[0], -m[1])):
        if end <= outer[1] and (start, end) != outer:
            continue
        matched.add(title)
        outer = (start, end)
    return [title for title in titles if title in matched]


def handoff_matches(db, titles, prompt):
    if not titles or not WORK_CUE.search(prompt):
        return []
    query = terms(ROUTING_FILLER.sub(" ", WORK_CUE.sub(" ", prompt)))
    if not query:
        return []
    matches = {title: set() for title in titles}
    rows = db.execute("""SELECT owner, value FROM entries WHERE scope='task' AND state='current'
                         AND (field IN ('goal','next','progress') OR field LIKE 'decision.%')""")
    for row in rows:
        if row["owner"] in matches:
            matches[row["owner"]].update(query.intersection(terms(row["value"])))
    frequency = Counter(token for tokens in matches.values() for token in tokens)
    scores = {title: sum(1 + log(len(titles) / frequency[token]) for token in tokens)
              for title, tokens in matches.items() if tokens}
    if not scores:
        return []
    # Keep close scores as candidates so context() asks instead of guessing.
    threshold = max(scores.values()) * 0.7
    return sorted((title for title in scores if scores[title] >= threshold),
                  key=lambda title: (-scores[title], title))


def route(db, session, prompt):
    titles = task_titles(db)
    clauses = re.split(r"[，,。；;!?！？\n]+|而是|改做|\bbut\b", prompt, flags=re.I)
    positive = [clause for clause in clauses if not NEGATED_ACTION.search(clause)]
    excluded_clause = len(positive) != len(clauses)
    if excluded_clause:
        excluded = {title for clause in clauses if NEGATED_ACTION.search(clause)
                    for title in exact_titles(titles, clause, normalize(clause))}
        prompt = " ".join(positive).strip()
        # Explicitly re-mentioned positives are still handled by exact matching.
        positive_names = exact_titles(titles, prompt, normalize(prompt))
        titles = [title for title in titles if title not in excluded or title in positive_names]
    text = normalize(prompt)
    exact = exact_titles(titles, prompt, text)
    if exact:
        return exact
    tokens = terms(prompt)
    keywords = []
    for title in titles:
        title_terms = terms(title)
        overlap = len(title_terms & tokens)
        if overlap and overlap >= min(2, len(title_terms)) and overlap * 2 >= len(title_terms):
            keywords.append(title)
    if keywords:
        return keywords
    prior = get_session(db, session)
    bound = prior["task"] if prior else None
    new_topic = bool(re.search(r"另[一外]|新任务|换个|new (task|topic)", prompt, re.I))
    # An explicit new subject must not fall back to the previous task.
    bare_continuation = bool(re.fullmatch(
        r"(请|我们)?(继续|接着|恢复)(吧|做|来|聊|上次的事|上次|上回|刚才那个|刚才的事|上一个任务)?|"
        r"(please)?(continue|resume)(please)?|上次做到哪[了里]?|下一步呢?|接下来(做什么|怎么做)", text))
    if new_topic:
        return []
    matched = handoff_matches(db, titles, prompt)
    if matched:
        return matched
    if excluded_clause:
        return []
    if bound in titles and (bare_continuation or re.search(
            r"^(改成|改为|改回|换成|把它|下一步|(?:这次|这里|这个|上面|刚才|那就)\s*(?:改|换|先做|用这个版本)|"
            r"change it|instead (?:use|change)|this time (?:change|use))",
            prompt.lstrip(), re.I)):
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
                         ORDER BY e.rowid DESC""", (scope, owner)).fetchall()


def bounded_records(data, rows, limit):
    if len(rows) > limit or any(len(r["value"]) > 450 for r in rows[:limit]):
        data["memory_truncated"] = True
    return [compact(r) for r in rows[:limit]]


def context(db, session, prompt, source):
    candidates = route(db, session, prompt)
    title = candidates[0] if len(candidates) == 1 else None
    data = {"prompt_source": source, "matched_task": title}
    overrides = preferences(db, "turn", source)
    turn_fields = {r["field"] for r in overrides}
    task_fields = set()
    shadowed = []
    if title:
        db.execute("UPDATE sessions SET task=? WHERE session=?", (title, session))
        rows = task_rows(db, title)
        task_fields = {r["field"] for r in rows}
        active_rows = [r for r in rows if r["field"] not in turn_fields]
        task_preferences = [r for r in active_rows if r["field"].startswith("preference.")]
        task_details = [r for r in active_rows if not r["field"].startswith("preference.")]
        task_details.sort(key=lambda r: r["field"].startswith("decision."))
        data["handoff"] = bounded_records(data, task_preferences, 8) + bounded_records(data, task_details, 12)
        shadowed.extend({"scope": "task", "field": r["field"], "id": r["id"]}
                        for r in rows if r["field"] in turn_fields)
    elif candidates:
        data["ask_which_task"] = candidates[:8]
    data["turn_preferences"] = bounded_records(data, overrides, 8)
    defaults = preferences(db, "global", "")
    overridden = turn_fields | task_fields
    data["project_defaults"] = bounded_records(data, [r for r in defaults if r["field"] not in overridden], 8)
    shadowed.extend({"scope": "global", "field": r["field"], "id": r["id"]}
                    for r in defaults if r["field"] in overridden)
    if shadowed:
        data["shadowed_preferences"] = shadowed[:16]
        if len(shadowed) > 16:
            data["memory_truncated"] = True
    return data


def hook_output(event_name, instruction, data):
    # Bound structured records before serialization so the JSON stays valid.
    while len(json.dumps(data, ensure_ascii=False)) > 7000:
        data["memory_truncated"] = True
        handoff = data.get("handoff", [])
        if handoff and handoff[-1]["field"].startswith("decision."):
            handoff.pop()
            continue
        if data.get("shadowed_preferences"):
            data["shadowed_preferences"].pop()
            continue
        lists = [v for v in data.values() if isinstance(v, list) and v]
        if not lists:
            break
        max(lists, key=lambda x: len(json.dumps(x, ensure_ascii=False))).pop()
    return {"hookSpecificOutput": {"hookEventName": event_name,
            "additionalContext": instruction + "\n" + json.dumps(data, ensure_ascii=False)}}
