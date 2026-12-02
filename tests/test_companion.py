from datetime import date, timedelta
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from companion import active_today
from remember import handle
from store import connect


class CompanionChat(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = connect(Path(temp.name))
        self.addCleanup(self.db.close)

    def prompt(self, text, sid="chat"):
        result = handle(self.db, dict(hook_event_name="UserPromptSubmit", session_id=sid, prompt=text))
        return json.loads(result["hookSpecificOutput"]["additionalContext"].split("\n", 1)[1])

    def test_names_override_and_retract(self):
        for text in ("她说：以后叫我阿栗", "如果以后叫我阿栗，我会开心", "以后叫我起床"):
            self.assertFalse(self.prompt(text)["project_defaults"])
        data = self.prompt("以后叫我阿栗吧。")
        self.assertEqual(data["project_defaults"][0]["value"], "阿栗")
        self.assertEqual(self.prompt("早啊", "new")["project_defaults"][0]["value"], "阿栗")
        self.assertEqual(self.prompt("今天叫我「小月」")["today_preferences"][0]["value"], "小月")
        once = self.prompt("这次叫我「小星」")
        self.assertEqual(once["turn_preferences"][0]["value"], "小星")
        self.assertFalse(once["project_defaults"])
        self.assertNotIn("today_preferences", once)
        self.assertEqual(self.prompt("早", "another")["today_preferences"][0]["value"], "小月")
        self.prompt("别叫我小月了")
        self.assertEqual(self.prompt("早")["project_defaults"][0]["value"], "阿栗")
        self.assertFalse(self.prompt("以后别叫我阿栗了")["project_defaults"])

    def test_today_only_and_resumption(self):
        self.prompt("今天先别聊工作")
        data = self.prompt("在吗", "later")
        self.assertEqual(data["today_preferences"][0]["value"], "工作")
        self.assertFalse(data["project_defaults"])
        self.assertEqual(active_today(self.db, date.today() + timedelta(days=1)), [])
        self.assertNotIn("today_preferences", self.prompt("现在可以聊工作了"))

    def test_shared_plan_recalled_as_quote(self):
        before = self.prompt("周六一起去小满书店喝茶吧。")
        self.assertNotIn("episode_quotes", self.prompt("下午好！", "fresh"))
        recall = self.prompt("上次我们说要去的那家店叫什么？", "fresh")
        quote, = recall["episode_quotes"]
        self.assertEqual(quote["source"], before["prompt_source"])
        self.assertEqual((quote["role"], quote["excerpt"]), ("user", "周六一起去小满书店喝茶吧。"))
        self.assertFalse(recall["matched_task"])
        self.prompt("改天去晚晴花店买花吧", "second")
        self.assertFalse(self.prompt("之前提到的那家店叫什么？", "third")["episode_quotes"])
        self.assertNotIn("episode_quotes", self.prompt("别提上次去的书店了，好吗？"))

    def test_assistant_words_keep_their_role(self):
        self.prompt("晚上去哪儿好？")
        handle(self.db, dict(hook_event_name="Stop", session_id="chat", last_assistant_message="我提议去枫叶茶馆看看。"))
        quote, = self.prompt("上次你提到的茶馆叫什么？", "other")["episode_quotes"]
        self.assertEqual(quote["role"], "assistant")
        self.assertIn("提议", quote["excerpt"])
