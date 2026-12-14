"""Request history is independent of the global audit display limit."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agentgate.core import Gate
from agentgate.fixtures import payload


class RequestAuditTests(unittest.TestCase):
    def test_exact_history_survives_global_limit_and_preserves_order(self):
        with TemporaryDirectory() as folder:
            gate = Gate(Path(folder) / "audit.sqlite", clock=lambda: 100.0)
            try:
                rid = gate.propose("first", payload())["id"]
                item = gate.inbox()[0]
                gate.decide(rid, item["digest"], True)
                for index in range(50):
                    gate.propose(f"other-{index}", payload())
                self.assertEqual(len(gate.audit()), 50)
                self.assertNotIn(rid, {event["request"] for event in gate.audit()})
                history = gate.audit(rid)
                self.assertEqual([e["request"] for e in history], [rid, rid])
                self.assertEqual([e["event"] for e in history],
                                 ["requested", "approved_and_created_mock_issue"])
                self.assertEqual(gate.audit(rid[:8]), [])
                self.assertEqual(gate.audit("missing"), [])
            finally:
                gate.close()
