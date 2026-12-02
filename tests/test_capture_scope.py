import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

RUNTIME = Path(__file__).resolve().parents[1] / "runtime"
sys.path.insert(0, str(RUNTIME))
from store import apply_entry, capture_prompt, connect, database_root, fingerprint, sync


class CaptureAndScope(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.db = connect(database_root(self.root, "")[0])
        self.addCleanup(self.db.close)

    def test_temporary_qualifier_and_mixed_scope(self):
        text = "今天不想聊工作；以后叫我阿栗。这次用法文，项目默认用中文。"
        source = capture_prompt(self.db, {"session_id": "s", "prompt": text})
        for scope in ("task", "global"):
            for excerpt in ("不想聊工作", "法文"):
                with self.subTest(scope=scope, excerpt=excerpt), self.assertRaisesRegex(ValueError, "turn scope"):
                    apply_entry(self.db, dict(scope=scope, field="preference.chat", quote=excerpt,
                                              value=excerpt, source=source, task="写作"))
        for scope, value in (("turn", "不想聊工作"), ("global", "阿栗"), ("global", "中文")):
            apply_entry(self.db, dict(scope=scope, field="preference."+value, quote=value,
                                      value=value, source=source))

    def test_mixed_and_historical_tool_records_are_searchable_without_becoming_user_claims(self):
        path = self.root / "events.jsonl"
        blocks = [{"type": "text", "text": "看看结果"},
                  {"type": "tool_result", "content": [{"type":"text", "text":"saved poster-v7.pdf"},
                                                      {"type":"image","source":{"data":"ignored-binary"}}]}]
        def record(content):
            return (json.dumps({"message":{"role":"user","content":content}}, ensure_ascii=False)+"\n").encode()
        mixed = record(blocks)
        old = record([{"type":"tool_result","content":"retry ARTIFACT-427"}])
        legacy_id = fingerprint("old")
        self.db.execute("INSERT INTO evidence VALUES(?, 's', 'user','jsonl',?, '')", (legacy_id,old))
        path.write_bytes(mixed)
        sync(self.db, "s", str(path))
        self.db.commit()

        def search(needle):
            result = subprocess.check_output([sys.executable, str(RUNTIME / "remember.py"), "--project",
                                              str(self.root), "search", needle], encoding="utf8")
            return json.loads(result)
        for needle in ("poster-v7.pdf", "ARTIFACT-427"):
            items = search(needle)
            self.assertEqual(len(items), 1)
            item = items[0]
            self.assertEqual(item["role"], "tool")
            with self.assertRaisesRegex(ValueError, "user source"):
                apply_entry(self.db, dict(scope="global", field="preference.note", source=item["id"],
                                          value=needle, quote=needle))
        self.assertEqual(search("看看结果")[0]["role"], "user")
        self.assertEqual(search("ignored-binary"), [])
        self.assertEqual(search("ARTIFACT-427")[0]["id"], legacy_id)
