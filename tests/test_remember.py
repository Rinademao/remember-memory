"""Exercise installed entry points with isolated project, settings, transcripts and database."""
import concurrent.futures
from contextlib import closing
import json
import os
from pathlib import Path
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]


class Pipeline(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="remember's project ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("REMEMBER_")}
        self.env["PYTHONUTF8"] = "1"
        self.settings = self.root / ".claude/settings.local.json"
        self.settings.parent.mkdir()
        old_path = self.settings.parent / "scripts/auto-save.ps1"
        old = f'powershell -NoProfile -ExecutionPolicy Bypass -File "{old_path}"'
        self.settings.write_text(json.dumps({"permissions": {"allow": []}, "hooks": {"Stop": [
            {"hooks": [{"type": "command", "command": "echo retained"}, {"type": "command", "command": old}]}]}}))
        self.install()
        self.cli = self.root / ".claude/remember/runtime/remember.py"
        self.log = self.root / "session.jsonl"
        self.log.touch()

    def run_cmd(self, args, data=None, ok=True):
        p = subprocess.run(args, cwd=self.root, env=self.env, input=json.dumps(data, ensure_ascii=False)
                           if data is not None else "", capture_output=True, text=True, encoding="utf8", timeout=45)
        if ok:
            self.assertEqual(p.returncode, 0, p.stderr)
        else:
            self.assertNotEqual(p.returncode, 0)
        return p.stdout

    def install(self):
        return self.run_cmd([sys.executable, REPO / "install.py", "-d", self.root])

    def cmd(self, *args, data=None, ok=True):
        raw = self.run_cmd([sys.executable, self.cli, *args], data, ok)
        return json.loads(raw) if raw.strip() and ok else None

    def hook(self, event, session="one", **extra):
        conf = json.loads(self.settings.read_text(encoding="utf8"))
        command = conf["hooks"][event][-1]["hooks"][0]["command"]
        payload = {"hook_event_name": event, "session_id": session,
                   "transcript_path": str(self.log if session == "one" else self.root / (session + ".jsonl")), **extra}
        raw = self.run_cmd(shlex.split(command), payload)
        if raw:
            block = json.loads(raw)["hookSpecificOutput"]
            self.assertEqual(block["hookEventName"], event)
            return json.loads(block["additionalContext"].split("\n", 1)[1])

    def prompt(self, message, session="one"):
        return self.hook("UserPromptSubmit", session, prompt=message)

    def apply(self, source, field, value, task="作品集", scope="task", **extra):
        obj = dict(source=source, field=field, value=value, scope=scope, task=task, quote=value, **extra)
        return self.cmd("apply", data=obj)["entries"][0]

    def test_task_switch_clarification_and_checkpoint(self):
        for name in ("作品集", "网站"):
            src = self.prompt("继续制作" + name)["prompt_source"]
            self.apply(src, "goal", name, task=name)
            self.cmd("checkpoint", data=dict(prompt=src, task=name, field="next", value="评测" + name))
        result = self.prompt("继续", "fresh")
        self.assertCountEqual(result["ask_which_task"], ["作品集", "网站"])
        result = self.prompt("继续改作品集", "fresh")
        self.assertEqual(result["matched_task"], "作品集")
        self.assertIn("评测作品集", [r["value"] for r in result["handoff"]])
        next_entry = next(r for r in result["handoff"] if r["field"] == "next")
        self.assertEqual(self.cmd("source", next_entry["source"], "--meta")["role"], "handoff")
        self.assertNotIn("网站", str(result))
        self.assertFalse(self.prompt("另开一个旅行计划", "fresh")["matched_task"])
        self.assertEqual(self.prompt("继续", "fresh")["matched_task"], "作品集")
        self.assertEqual(self.prompt("作品集和网站", "fresh")["ask_which_task"], ["作品集", "网站"])
        self.assertEqual(self.prompt("继续", "fresh")["matched_task"], "作品集")
        self.assertEqual(self.prompt("继续网站", "fresh")["matched_task"], "网站")
        self.assertIsNone(self.prompt("为什么天空是蓝色的", "fresh")["matched_task"])
        self.assertEqual(self.prompt("继续", "fresh")["matched_task"], "网站")
        unknown = self.prompt("继续准备考试", "unbound")
        self.assertIsNone(unknown["matched_task"])
        self.assertNotIn("ask_which_task", unknown)
        self.assertIn("评测作品集", self.run_cmd([sys.executable, self.cli, "export", "作品集"]))

    def test_scope_replacement_retraction_and_proposals(self):
        src = self.prompt("以后默认中文，作品集用英文")["prompt_source"]
        global_id = self.apply(src, "preference.language", "中文", scope="global")
        task_id = self.apply(src, "preference.language", "英文")
        src2 = self.prompt("作品集先做 A")["prompt_source"]
        first = self.apply(src2, "decision.demo", "A")
        request = "作品集改为 B，这次用法文，作品集以后用西班牙文，项目默认改为日文"
        choice = self.prompt(request)
        self.assertFalse(choice["project_defaults"])
        self.assertEqual(choice["shadowed_preferences"],
                         [{"scope": "global", "field": "preference.language", "id": global_id}])
        src3 = choice["prompt_source"]
        self.apply(src3, "preference.language", "法文", scope="turn")
        # Replay the same submit before the transcript advances.
        result = self.prompt(request)
        self.assertEqual(result["turn_preferences"][0]["value"], "法文")
        self.assertFalse(any(r["field"] == "preference.language" for r in result["handoff"]))
        self.assertFalse(result["project_defaults"])
        self.assertCountEqual(result["shadowed_preferences"], [
            {"scope": "task", "field": "preference.language", "id": task_id},
            {"scope": "global", "field": "preference.language", "id": global_id},
        ])
        previous = {item["scope"]: item["id"] for item in result["shadowed_preferences"]}
        self.apply(src3, "preference.language", "日文", scope="global", previous=previous["global"])
        self.apply(src3, "preference.language", "西班牙文", previous=previous["task"])
        second = self.apply(src3, "decision.demo", "B", previous=first)
        self.assertEqual(second, self.apply(src3, "decision.demo", "B", previous=first))
        src4 = self.prompt("作品集以后也许用 C")["prompt_source"]
        self.apply(src4, "decision.demo", "C", mode="propose")
        result = self.prompt("继续作品集", "fresh")
        self.assertFalse(result["turn_preferences"])
        fields = {r["field"]: r["value"] for r in result["handoff"]}
        self.assertEqual(fields, {"preference.language": "西班牙文", "decision.demo": "B"})
        scope = self.prompt("别的话题", "other")["project_defaults"]
        self.assertEqual(scope[0]["value"], "日文")
        self.assertEqual(self.run_cmd([sys.executable, self.cli, "source", src3]), request)
        src5 = self.prompt("取消这个决定")["prompt_source"]
        self.cmd("apply", data=dict(scope="task", task="作品集", field="decision.demo",
                                   mode="retract", previous=second, source=src5, quote="取消"))
        history = self.cmd("show", "作品集", "--history")
        self.assertCountEqual([r["state"] for r in history if r["field"] == "decision.demo"],
                              ["superseded", "superseded", "proposed", "retracted"])

    def test_short_title_and_export_order(self):
        task = "API"
        src = self.prompt("API active done use English choice progress next")["prompt_source"]
        for field, value in [("progress", "progress"), ("preference.language", "English"),
                             ("goal", "API"), ("decision.demo", "choice"), ("next", "next")]:
            self.apply(src, field, value, task=task)
        status = self.apply(src, "status", "active", task=task)
        self.assertEqual(self.prompt("继续 API", "fresh")["matched_task"], task)
        self.assertIsNone(self.prompt("Explain capital assets", "fresh")["matched_task"])
        exported = self.run_cmd([sys.executable, self.cli, "export", task])
        self.assertEqual([line[3:] for line in exported.splitlines() if line.startswith("## ")],
                         ["goal", "status", "progress", "next", "decision.demo", "preference.language"])
        src = self.prompt("API is done")["prompt_source"]
        done = self.apply(src, "status", "done", task=task, previous=status)
        self.assertEqual(self.cmd("list"), {"active": [], "all": ["API"]})
        reopen = self.prompt("reopen API, mark it active", "fresh")
        self.assertIsNone(reopen["matched_task"])
        self.apply(reopen["prompt_source"], "status", "active", task=task, previous=done)
        self.assertEqual(self.prompt("继续", "fresh")["matched_task"], task)

    def test_nested_task_titles_keep_independent_mentions(self):
        titles = ["API", "API 网关", "作品集", "作品集 v2"]
        src = self.prompt("建立 API、API 网关、作品集和作品集 v2")["prompt_source"]
        for title in titles:
            self.apply(src, "goal", title, task=title)
        for message, title in [
            ("继续 API 网关，顺便解释 capital", "API 网关"),
            ("继续 API", "API"),
            ("继续作品集 v2", "作品集 v2"),
        ]:
            with self.subTest(message=message):
                self.assertEqual(self.prompt(message, "fresh")["matched_task"], title)
        for message, tasks in [
            ("API 和 API 网关", ["API", "API 网关"]),
            ("作品集 v2 和作品集", ["作品集", "作品集 v2"]),
            ("API 网关或作品集 v2", ["API 网关", "作品集 v2"]),
        ]:
            with self.subTest(message=message):
                self.assertCountEqual(self.prompt(message, "fresh")["ask_which_task"], tasks)
        for prompt in ("改回上一版", "  换成原先的版本"):
            self.assertEqual(self.prompt(prompt, "fresh")["matched_task"], "作品集 v2")

    def test_checkpoint_rejects_non_string_values(self):
        source = self.prompt("继续作品集")["prompt_source"]
        before = self.cmd("doctor")["sources"]
        for value in (123, None):
            with self.subTest(value=value):
                result = subprocess.run(
                    [sys.executable, self.cli, "checkpoint"], cwd=self.root, env=self.env,
                    input=json.dumps({"prompt": source, "task": "作品集", "field": "progress", "value": value}),
                    capture_output=True, text=True, encoding="utf8", timeout=45,
                )
                self.assertEqual(result.returncode, 1)
                self.assertEqual(result.stderr.strip(), "Remember: checkpoint value must be a string")
        self.assertEqual(self.cmd("doctor")["sources"], before)
        self.assertEqual(self.cmd("list")["all"], [])

    def test_capture_bytes_partial_line_restart_and_concurrency(self):
        row = {"uuid": "m1", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "---\n**User** literal"}, {"type": "tool_use", "input": {"x": 1}}]}}
        raw = (json.dumps(row) + "\r\n").encode()
        self.log.write_bytes(raw + b'{"uuid":')
        self.hook("Stop", last_assistant_message="final text")
        with self.log.open("ab") as f:
            f.write(b'"m2","message":{"role":"user","content":"second"}}\n')
        self.hook("SessionStart", "fresh")
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(lambda _: self.hook("Stop", last_assistant_message="final text"), range(6)))
        database = self.root / ".claude/memory/remember-v2/memory.sqlite3"
        with closing(sqlite3.connect(database)) as db:
            records = [r[0] for r in db.execute("SELECT raw FROM evidence WHERE origin='jsonl' ORDER BY rowid")]
            self.assertEqual(records, self.log.read_bytes().splitlines(keepends=True))
            self.assertEqual(db.execute("SELECT count(*) FROM evidence WHERE origin='stop-final'").fetchone()[0], 1)
        self.assertEqual(self.cmd("doctor")["integrity"], "ok")

    def test_legacy_same_day_and_installer_merge(self):
        legacy = self.root / ".claude/memory/chatlog/20261128"
        legacy.mkdir(parents=True)
        first = legacy / "090000_auto.md"
        first.write_bytes(b"first")
        self.install()
        (legacy / "110000_auto.md").write_bytes(b"second")
        self.assertEqual(self.cmd("migrate")["imported"], 1)
        self.assertEqual(self.cmd("migrate")["imported"], 0)
        self.assertEqual(len(self.cmd("legacy")), 2)
        self.assertEqual(first.read_bytes(), b"first")
        conf = json.loads(self.settings.read_text("utf8"))
        stop = [h["command"] for group in conf["hooks"]["Stop"] for h in group["hooks"]]
        self.assertEqual(len(stop), 2)
        self.assertIn("echo retained", stop)
        self.assertIn("permissions", conf)
        self.assertEqual(len(conf["hooks"]["SessionStart"]), 1)
        self.settings.write_text("{bad")
        self.run_cmd([sys.executable, REPO / "install.py", "-d", self.root], ok=False)
        self.assertEqual(self.settings.read_text(), "{bad")

    def test_atomic_batch_stale_write_and_scope(self):
        src = self.prompt("选择 A 还是 B")["prompt_source"]
        base = dict(scope="task", task="选择", source=src, field="goal", value="A", quote="A")
        self.cmd("apply", data=[base, {**base, "field": "progress", "quote": "missing"}], ok=False)
        self.assertEqual(self.cmd("list")["active"], [])
        first = self.cmd("apply", data=base)["entries"][0]
        self.cmd("apply", data={**base, "value": "B", "quote": "B"}, ok=False)
        self.assertEqual(self.cmd("show", "选择")[0]["id"], first)
        self.prompt("新的一轮")
        self.cmd("apply", data={**base, "scope": "turn", "field": "preference.language"}, ok=False)

    def test_skill_edits_are_preserved_and_backup_is_restorable(self):
        skill = self.root / ".claude/skills/remember/SKILL.md"
        skill.write_bytes(b"my own skill")
        self.run_cmd([sys.executable, REPO / "install.py", "-d", self.root], ok=False)
        self.assertEqual(skill.read_bytes(), b"my own skill")
        self.run_cmd([sys.executable, REPO / "install.py", "-d", self.root, "--force"])
        backups = self.root / ".claude/remember/backups"
        self.assertTrue(any(p.read_bytes() == b"my own skill" for p in backups.rglob("SKILL.md")))

    @unittest.skipUnless(shutil.which("node"), "Node.js not available")
    def test_node_installer(self):
        self.run_cmd(["node", REPO / "bin/install.js", "-d", self.root])
        self.assertEqual(self.hook("SessionStart"), {"project_defaults": []})

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell"), "Windows PowerShell required")
    def test_powershell_installer(self):
        installer = ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                     REPO / "install.ps1", "-ProjectDir", self.root]
        before = self.settings.read_bytes()
        self.assertIn("with -ApplySettings to enable hooks", self.run_cmd(installer))
        self.assertEqual(self.settings.read_bytes(), before)
        self.run_cmd([*installer, "-ApplySettings"])
        self.assertTrue(self.prompt("hello")["prompt_source"])


if __name__ == "__main__":
    unittest.main()
