import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "runtime"))
from recall import route
from store import apply_entry, capture_prompt, connect


class HandoffRouting(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.db = connect(Path(temp.name))
        self.addCleanup(self.db.close)
        self.add("作品集", "next", "请两位同学做盲测")
        self.add("官网改版", "progress", "检查按钮的颜色对比度")
        self.add("发票整理", "goal", "核对九月的交通票据")

    def add(self, task, field, value, previous=None):
        source = capture_prompt(self.db, {"session_id": task, "prompt": value})
        return apply_entry(self.db, dict(task=task, scope="task", field=field, value=value,
                                         quote=value, source=source, previous=previous))

    def test_indirect_task_continuation(self):
        for prompt, title in [("接着做颜色对比度那件事", "官网改版"), ("盲测准备好了吗", "作品集"),
                              ("九月的交通票据核对到哪了", "发票整理")]:
            with self.subTest(prompt=prompt):
                self.assertEqual(route(self.db, "fresh", prompt), [title])

    def test_negation_and_casual_chat(self):
        self.assertEqual(route(self.db, "fresh", "今天先不要继续作品集"), [])
        self.assertEqual(route(self.db, "fresh", "作品集先放一放，接着做颜色对比度那件事"), ["官网改版"])
        self.assertEqual(route(self.db, "fresh", "我昨天和同学吃饭聊了盲测"), [])
        self.assertEqual(route(self.db, "作品集", "那就陪我聊聊晚饭吧"), [])
        self.assertEqual(route(self.db, "作品集", "这次改用第二版"), ["作品集"])

    def test_shared_or_obsolete_evidence(self):
        prev = self.add("官网改版", "decision.artifact", "盲测记录")
        self.assertCountEqual(route(self.db, "fresh", "盲测准备好了吗"), ["官网改版","作品集"])
        self.add("官网改版", "decision.artifact", "海报稿-v7.pdf", prev)
        self.assertEqual(route(self.db, "fresh", "盲测准备好了吗"), ["作品集"])
        self.assertEqual(route(self.db, "fresh", "继续海报稿-v7.pdf"), ["官网改版"])
        self.add("官网改版", "status", "done")
        self.assertEqual(route(self.db, "fresh", "继续海报稿-v7.pdf"), [])
