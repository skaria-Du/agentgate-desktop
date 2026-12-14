from pathlib import Path
import tempfile
import unittest
from agentgate.advisory import assessment, body_diff, recommend
from agentgate.appearance import DEFAULT, get_theme, save_theme
from agentgate.core import ACTION, REPO


def sample(**updates):
    return {"id": "new123456", "state": "pending", "expires": 150, "op": ACTION,
            "repo": REPO, "agent": "test", "title": "same title", "body": "text"} | updates


class AdvisoryTest(unittest.TestCase):
    def test_repeat_mutation_warns_without_executing(self):
        item = sample()
        for state in ("denied", "executed"):
            with self.subTest(state=state):
                prev = sample(id="old123456", state=state, expires=130)
                verdict, _, detail = recommend(item, [item, prev], 100)
                self.assertEqual(verdict, "reject")
                self.assertIn("old12345", detail)
        self.assertEqual(item["state"], "pending")

    def test_changed_body_prompts_reread(self):
        prev = sample(id="old00", state="executed", expires=130, body="old")
        self.assertEqual(recommend(sample(), [prev], 100)[1], "建议仔细核对")
        self.assertEqual(recommend(sample(), [prev | {"agent":"other"}], 100)[1], "需要人工确认")

    def test_comparison_uses_full_id_and_preserves_duplicate_priority(self):
        item = sample(id="aaaaaaaa-current")
        recent = sample(id="aaaaaaaa-prior", state="executed", expires=149, body="recent")
        earlier = sample(id="earlier", state="denied", expires=147, body="earlier")
        history = [item, recent | {"id": "other-agent", "agent": "other"},
                   recent | {"id": "other-repo", "repo": "other"},
                   recent | {"id": "other-op", "op": "other"},
                   recent | {"id": "open", "state": "pending"},
                   recent | {"id": "timed-out", "state": "expired"}, recent, earlier]
        self.assertIs(assessment(item, history, 100)[3], recent)
        duplicate = earlier | {"body": item["body"]}
        verdict, _, _, prior = assessment(item, history + [duplicate], 100)
        self.assertEqual((verdict, prior), ("reject", None))
        self.assertIsNone(assessment(item, history, 150)[3])

    def test_comparison_excludes_newer_requests_with_equal_expiry(self):
        item = sample()
        newer = sample(id="newer", state="executed", body="newer")
        older = sample(id="older", state="denied", body="older")
        self.assertEqual(assessment(item, [newer, item, older], 100)[3]["id"], "older")

    def test_body_diff_preserves_invisible_and_unicode_changes(self):
        self.assertIn("U+0020", body_diff("同一行", "同一行 "))
        self.assertIn("U+000A", body_diff("同一行", "同一行\n"))
        self.assertIn("正文结束", body_diff("同一行\n", "同一行"))
        self.assertIn("U+00E9", body_diff("café", "café"))
        self.assertIn("U+1F680", body_diff("中文🙂", "中文🚀"))
        self.assertIn("第 2000 个字符", body_diff("x" * 1999 + "a", "x" * 1999 + "b"))

    def test_expired_or_wrong_scope(self):
        self.assertEqual(recommend(sample(), [], 150)[0], "closed")
        self.assertEqual(recommend(sample(repo="other/repo"), [], 100)[0], "reject")

    def test_prefs_are_atomic_and_validate(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "style.json"
            self.assertEqual(get_theme(path), DEFAULT)
            save_theme(path, "graphite")
            self.assertEqual(get_theme(path), "graphite")
            self.assertEqual(len(list(Path(d).iterdir())), 1)
            with self.assertRaises(ValueError):
                save_theme(path, "unsupported")
            path.write_text("{invalid", encoding="utf-8")
            self.assertEqual(get_theme(path), DEFAULT)
