from pathlib import Path
import tempfile
import unittest
from agentgate.advisory import recommend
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
