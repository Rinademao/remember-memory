"""Retrieve quotations for explicit recollection, independently of the task handoff."""
import re
import unicodedata


RECALL = re.compile(r"上次|之前|以前|当时|那次|那天|还记得|回忆|\blast time\b|\bremember when\b", re.I)
QUESTION = re.compile(r"[?？]|还记得|回忆一下|提醒我|什么|哪[个里家天]|怎么|是谁|\bremind me\b", re.I)
OPT_OUT = re.compile(r"(?:别|不要|不想|不用|不必|先不).{0,7}(?:提|讲|说|聊|想起|回忆|提醒|记住)|别提|\b(?:don't|do not) (?:recall|remind|bring up)", re.I)
FILLER = re.compile(
    r"我们|咱们|你我|那个|这个|那家|那本|那部|那首|那件|当时|上次|之前|以前|那次|那天|"
    r"还记得|记不记得|记得|叫什么|叫什么名字|什么|哪里|哪家|名字|说要|说过|说的|提到|"
    r"来着|一起|怎么|可以|帮我|回忆一下|回忆|告诉我|后来|是不是|有没有|你知道|的|吗|呢|了|吧|"
    r"\b(?:what|where|when|was|were|we|the|our|you|me|did|about|that|remember|last|time|said|called|is|it|to)\b",
    re.I)
PLACES = re.compile(r"那家店|这家店|哪家店|书店|花店|餐厅|小馆|茶馆|咖啡馆|咖啡店|面馆|饭店|甜品店")


def keys(text):
    text = unicodedata.normalize("NFKC", text).casefold()
    result = set(re.findall(r"[a-z0-9][a-z0-9_-]+", FILLER.sub(" ", text)))
    for run in re.findall(r"[\u3400-\u9fff]+", FILLER.sub(" ", text)):
        result.update(run[i:i + 2] for i in range(len(run) - 1))
    if PLACES.search(text):
        result.add("@place")
    return result


def is_recall(text):
    return RECALL.search(text) and QUESTION.search(text)


def update_index(db):
    # Build once on first use, then process only newly archived conversation rows.
    db.execute("""CREATE TABLE IF NOT EXISTS episode_terms(
               term TEXT NOT NULL, evidence_row INTEGER NOT NULL,
               PRIMARY KEY(term,evidence_row)) WITHOUT ROWID""")
    db.execute("CREATE TABLE IF NOT EXISTS episode_cursor(last_row INTEGER PRIMARY KEY)")
    cursor = db.execute("SELECT last_row FROM episode_cursor").fetchone()
    last = cursor[0] if cursor else 0
    end = db.execute("SELECT coalesce(max(rowid),0) FROM evidence").fetchone()[0]
    if end == last:
        return
    for row in db.execute("""SELECT rowid,substr(body,1,4000) FROM evidence
                          WHERE rowid>? AND rowid<=? AND ((role='user' AND origin='prompt')
                          OR (role='assistant' AND origin='stop-final'))""", (last, end)):
        if not row[1] or is_recall(row[1]) or OPT_OUT.search(row[1]):
            continue
        db.executemany("INSERT OR IGNORE INTO episode_terms VALUES (?,?)",
                       ((term, row[0]) for term in keys(row[1])))
    db.execute("DELETE FROM episode_cursor")
    db.execute("INSERT INTO episode_cursor VALUES (?)", (end,))


def recall_episodes(db, session, prompt, current_source):
    """Return independently attributable excerpts, or abstain on a weak/ambiguous match."""
    if not is_recall(prompt) or OPT_OUT.search(prompt):
        return []
    query = sorted(keys(prompt[:1000]), key=lambda x: (-len(x), x))[:32]
    if not query:
        return []
    update_index(db)
    # Only selective keys can nominate an episode. Bound materialized candidates
    # per key; a generic term shared by many records should trigger clarification.
    scores = {}
    for term in query:
        rows = db.execute("""SELECT evidence_row FROM episode_terms WHERE term=?
                          ORDER BY evidence_row DESC LIMIT 33""", (term,)).fetchall()
        if not rows or len(rows) > 32:
            continue
        weight = (0.35 if term == "@place" else 1.0) / len(rows)**0.5
        for row in rows:
            scores[row[0]] = scores.get(row[0], 0) + weight
    candidates = []
    seen = set()
    for row_id in sorted(scores, key=lambda i: (scores[i], i), reverse=True)[:32]:
        row = db.execute("""SELECT id,session,role,substr(body,1,4000) AS body
                         FROM evidence WHERE rowid=?""", (row_id,)).fetchone()
        if row["id"] == current_source or row["body"].strip() == prompt.strip():
            continue
        signature = (row["role"], row["body"].strip())
        if signature in seen:
            continue
        seen.add(signature)
        body = row["body"]
        match = next((term for term in query if term != "@place" and term in body.casefold()), "")
        place = PLACES.search(body)
        offset = body.casefold().find(match) if match else place.start() if place else 0
        start = max(0, offset - 110)
        excerpt = body[start:start + 330]
        record = dict(source=row["id"], session=row["session"], role=row["role"], excerpt=excerpt)
        candidates.append((scores[row_id], record))
    if not candidates:
        return []
    top_score, top = candidates[0]
    # Different conversations with comparably plausible references cannot resolve
    # a singular recollection. Within one conversation return the original quotes.
    plausible = [r for score, r in candidates if score >= top_score * 0.8]
    if top_score <= 0.35:
        # Let the assistant echo a user's venue without turning one conversation
        # into two candidates. Different names (including two in one quote)
        # are ambiguous; the caller can ask for a clue.
        venue = re.compile(r"([\u3400-\u9fff]{2}(?:书店|花店|餐厅|小馆|茶馆|咖啡馆|咖啡店|面馆|饭店|甜品店))")
        user_quotes = [r for r in plausible if r["role"] == "user"]
        names = {name for r in plausible for name in venue.findall(r["excerpt"])}
        if len(names) != 1 or any(not venue.search(r["excerpt"]) for r in plausible):
            return []
        if user_quotes:
            plausible = user_quotes
            top = plausible[0]
    if any(r["session"] != top["session"] for r in plausible) or len(plausible) > 3:
        return []
    return plausible
