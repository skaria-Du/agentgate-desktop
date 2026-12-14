from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tempfile
import unittest

from agentgate.api import call, start
from agentgate.core import Gate, GateError, TTL
from agentgate.fixtures import payload


class GateTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.now = 2000.0
        self.path = Path(self.temp.name) / "test.sqlite"
        self.gate = Gate(self.path, clock=lambda: self.now)
        self.addCleanup(lambda: self.gate.close())

    def get(self, proposed):
        rid = self.gate.propose("test", proposed)["id"]
        return next(i for i in self.gate.inbox() if i["id"] == rid)

    def test_approval_is_for_reviewed_digest(self):
        original = self.get(payload(body="original"))
        newer = self.get(payload(body="edited"))
        with self.assertRaisesRegex(GateError, "review_changed"):
            self.gate.decide(newer["id"], original["digest"], True)
        self.assertEqual(self.gate.issues(), [])
        self.gate.decide(original["id"], original["digest"], True)
        self.assertEqual([r["body"] for r in self.gate.issues()], ["original"])
        self.assertEqual(self.gate.status("test", newer["id"])["state"], "pending")

    def test_expired_and_denied_cannot_be_executed(self):
        denied = self.get(payload())
        self.gate.decide(denied["id"], denied["digest"], False)
        with self.assertRaisesRegex(GateError, "denied"):
            self.gate.decide(denied["id"], denied["digest"], True)
        expired = self.get(payload())
        self.now += TTL
        with self.assertRaisesRegex(GateError, "expired"):
            self.gate.decide(expired["id"], expired["digest"], True)
        self.assertEqual(self.gate.issues(), [])

    def test_restart_preserves_consumption(self):
        proposed = payload()
        item = self.get(proposed)
        self.gate.decide(item["id"], item["digest"], True)
        self.gate.close()
        self.gate = Gate(self.path, clock=lambda: self.now)
        with self.assertRaisesRegex(GateError, "nonce_already_used"):
            self.gate.propose("test", proposed)
        with self.assertRaisesRegex(GateError, "executed"):
            self.gate.decide(item["id"], item["digest"], True)
        self.assertEqual(len(self.gate.issues()), 1)

    def test_receipt_tracks_same_title_requests_after_restart(self):
        accepted, rejected, expired = [self.get(payload("Same title", body))
                                      for body in ("accepted body", "rejected body", "expired body")]
        approve = self.gate.decide(accepted["id"], accepted["digest"], True)
        self.gate.decide(rejected["id"], rejected["digest"], False)
        self.now += TTL
        pending = self.gate.receipt(expired["id"])
        self.assertEqual(pending["state"], "pending")
        self.assertEqual(len(pending["events"]), 1)
        self.assertEqual(len(self.gate.audit()), 5)  # Lookup did not expire or log anything.
        self.gate.inbox()
        self.gate.close()
        self.gate = Gate(self.path, clock=lambda: self.now)

        for row, state, event, issue in (
            (accepted, "executed", "approved_and_created_mock_issue", approve["issue"]),
            (rejected, "denied", "denied", None),
            (expired, "expired", "expired", None),
        ):
            with self.subTest(state=state):
                receipt = self.gate.receipt(row["id"])
                self.assertEqual((receipt["id"], receipt["agent"], receipt["repo"]),
                                 (row["id"], row["agent"], row["repo"]))
                self.assertEqual((receipt["state"], receipt["issue"]), (state, issue))
                self.assertEqual([e["event"] for e in receipt["events"]], ["requested", event])
                self.assertEqual(receipt["events"][0]["time"], 2000.0)
                self.assertNotIn("body", receipt)
        with self.assertRaisesRegex(GateError, "not_found"):
            self.gate.receipt(accepted["id"][:8])
        self.assertEqual(len(self.gate.audit()), 6)
        self.assertEqual([i["body"] for i in self.gate.issues()], ["accepted body"])

    def test_two_connections_race(self):
        item = self.get(payload())
        second = Gate(self.path, clock=lambda: self.now)
        self.addCleanup(second.close)
        def attempt(conn):
            try:
                conn.decide(item["id"], item["digest"], True)
                return "success"
            except GateError as e:
                return f"{e.status}:{e.code}"
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = sorted(pool.map(attempt, [self.gate, second]))
        self.assertEqual(results, ["409:executed", "success"])
        self.assertEqual(len(self.gate.issues()), 1)

    def test_scope_and_shape(self):
        for bad in [payload(repo="another/repo"), {**payload(), "op": "issue.delete"},
                    {**payload(), "url": "https://example.com"}, payload(title=""),
                    payload(title="bad\u202etest"), payload(body="x"*2001)]:
            with self.subTest(bad=bad.get("op")):
                with self.assertRaises(GateError):
                    self.gate.propose("test", bad)
        self.assertEqual(self.gate.inbox(), [])

    def test_http_agent_boundary(self):
        server, tokens = start(self.gate, ("one", "two"))
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        port = server.server_port
        self.assertEqual(call(port, "wrong", "/v1/issues")[0], 401)
        one, two = tokens["one"], tokens["two"]
        code, pending = call(port, one, "/v1/requests", payload())
        self.assertEqual(code, 202)
        path = "/v1/requests/" + pending["id"]
        self.assertEqual(call(port, two, path)[0], 404)
        self.assertEqual(call(port, one, path + "/approve", {})[0], 404)
        self.assertEqual(call(port, one, "/v1/issues")[1]["issues"], [])

    def test_queue_bound(self):
        for _ in range(12):
            self.gate.propose("test", payload())
        with self.assertRaisesRegex(GateError, "pending_limit"):
            self.gate.propose("test", payload())
        self.now += TTL
        self.assertEqual(self.gate.propose("test", payload())["state"], "pending")


if __name__ == "__main__":
    unittest.main()
