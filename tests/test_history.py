import unittest

from agentgate.core import Gate, TTL
from agentgate.fixtures import payload
from agentgate.history import history_page


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.gate = Gate(":memory:", clock=lambda: self.now)
        self.addCleanup(self.gate.close)

    def page(self, **kwargs):
        with self.gate.lock:
            return history_page(self.gate.db, **kwargs)

    def test_empty_snapshot_stays_empty(self):
        empty = self.page()
        self.assertEqual(empty, {"items": [], "high": 0, "next": None})
        self.gate.propose("agent", payload())
        self.assertEqual(self.page(high=empty["high"]), empty)
        self.assertEqual(len(self.page()["items"]), 1)

    def test_latest_event_per_request_beyond_global_audit_limit(self):
        ids = []
        for _ in range(30):
            rid = self.gate.propose("agent", payload())["id"]
            self.gate.decide(rid, self.gate.inbox()[0]["digest"], False)
            ids.append(rid)
        self.assertEqual(len(self.gate.audit()), 50)
        seen = []
        page = self.page(limit=10)
        for number in range(3):
            self.assertEqual(len(page["items"]), 10)
            for item in page["items"]:
                self.assertEqual(set(item), {"request", "time", "event"})
                self.assertEqual(item["event"], "denied")
                seen.append(item["request"])
            if number < 2:
                self.assertIsNotNone(page["next"])
                page = self.page(high=page["high"], before=page["next"], limit=10)
        self.assertIsNone(page["next"])
        self.assertEqual(seen, ids[::-1])  # All timestamps are equal.

    def test_interleaved_decisions_and_new_requests_wait_for_refresh(self):
        older = self.gate.propose("agent", payload())["id"]
        newer = self.gate.propose("agent", payload())["id"]
        second, first = self.gate.inbox()
        self.gate.decide(older, first["digest"], True)
        page = self.page(limit=1)
        self.assertEqual(page["items"][0]["request"], older)
        self.gate.decide(newer, second["digest"], False)
        newest = self.gate.propose("agent", payload())["id"]
        tail = self.page(high=page["high"], before=page["next"], limit=1)
        self.assertEqual(tail["items"], [{"request": newer, "event": "requested", "time": self.now}])
        self.assertIsNone(tail["next"])
        self.assertEqual(self.page(high=page["high"], limit=1), page)
        self.assertEqual([r["request"] for r in self.page()["items"]], [newest, newer, older])

    def test_browsing_never_expires_or_logs(self):
        rid = self.gate.propose("agent", payload())["id"]
        self.now += TTL
        changes = self.gate.db.total_changes
        self.assertEqual(self.page()["items"][0]["event"], "requested")
        self.assertEqual(self.gate.receipt(rid)["state"], "pending")
        self.assertEqual(self.gate.db.total_changes, changes)
        self.assertFalse(self.gate.db.in_transaction)

    def test_invalid_parameters(self):
        for key, value in (("limit", 0), ("limit", 101), ("limit", True),
                           ("before", -1), ("before", "3"), ("high", 2**63), ("high", 1.5)):
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.page(**{key: value})
