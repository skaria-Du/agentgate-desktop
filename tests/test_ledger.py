from datetime import datetime, timezone
import unittest
from unittest.mock import patch

from agentgate.core import Gate, REPO, TTL, canonical, digest
from agentgate.fixtures import payload
from agentgate.ledger import check_receipt, receipt_time_label


class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.now = 1700000000.0
        self.gate = Gate(":memory:", clock=lambda: self.now)
        self.addCleanup(self.gate.close)
        self.db = self.gate.db

    def request(self, approve=None):
        rid = self.gate.propose("tester", payload("标题", "正文\n"))["id"]
        item = self.gate.inbox()[0]
        if approve is not None:
            self.gate.decide(rid, item["digest"], approve)
        return rid

    def assert_problem(self, rid, *codes):
        result = check_receipt(self.gate, rid)
        self.assertEqual(result["status"], "mismatch")
        self.assertEqual(result["problems"], list(codes))
        self.assertIsNone(result["issue"])
        return result

    def test_projection_matches_each_state_without_payload(self):
        items = [self.request(True), self.request(False), self.request()]
        self.now += TTL
        items.append(self.request())
        for rid in items:
            expected = self.gate.receipt(rid)
            self.assertEqual(check_receipt(self.gate, rid),
                             {**expected, "status": "ok", "problems": []})
        missing = check_receipt(self.gate, items[0][:8])
        self.assertEqual(missing["status"], "not_found")
        self.assertEqual(missing["events"], [])

    def test_read_is_one_select_and_does_not_expire_pending(self):
        rid = self.request()
        self.now += TTL
        self.db.execute("PRAGMA query_only=ON")
        statements = []
        self.db.set_trace_callback(statements.append)
        receipt = check_receipt(self.gate, rid)
        self.assertEqual(len(statements), 1)
        self.assertTrue(statements[0].lstrip().startswith("SELECT"))
        self.assertEqual((receipt["status"], receipt["state"]), ("ok", "pending"))
        self.assertEqual(len(receipt["events"]), 1)

    def test_invalid_snapshots_and_stale_digest(self):
        rid = self.request(True)
        self.db.execute("UPDATE requests SET digest='失效'")
        self.assert_problem(rid, "digest_mismatch")
        for raw in ("{", "[]", "{}", b"blob", "非 ASCII", "[" * 1500):
            with self.subTest(raw=str(raw)[:8]):
                self.db.execute("UPDATE requests SET snapshot=?", (raw,))
                result = self.assert_problem(rid, "invalid_snapshot", "digest_mismatch")
                self.assertIsNone(result["repo"])

    def test_valid_hash_is_not_enough_to_match_the_record(self):
        rid = self.request()
        snapshot = canonical({"agent": "tester", **payload(repo="other/repo")})
        self.db.execute("UPDATE requests SET snapshot=?, digest=?", (snapshot, digest(snapshot)))
        self.assertIsNone(self.assert_problem(rid, "binding_mismatch")["repo"])
        self.db.execute("UPDATE requests SET state='unrecognized'")
        self.assertIsNone(self.assert_problem(rid, "binding_mismatch", "invalid_state")["state"])

    def test_unexpected_issue_on_denied_request(self):
        rid = self.request(False)
        self.db.execute("INSERT INTO issues(request,repo,title,body) VALUES(?,?,?,?)",
                        (rid, REPO, "标题", "正文\n"))
        self.assert_problem(rid, "issue_mismatch")

    def test_effect_link_and_exact_body(self):
        first, second = self.request(True), self.request(True)
        self.db.execute("UPDATE issues SET body='正文' WHERE request=?", (first,))
        self.assert_problem(first, "issue_mismatch")
        self.assertEqual(check_receipt(self.gate, second)["status"], "ok")
        self.db.execute("UPDATE requests SET issue=NULL WHERE id=?", (second,))
        self.assert_problem(second, "issue_mismatch")
        self.db.execute("DELETE FROM issues WHERE request=?", (first,))
        self.assert_problem(first, "issue_mismatch")

    def test_missing_duplicate_or_wrong_actor(self):
        rid = self.request(True)
        self.db.execute("UPDATE audit SET actor='wrong' WHERE event='requested'")
        result = self.assert_problem(rid, "audit_mismatch")
        self.assertNotIn("wrong", str(result))
        self.db.execute("UPDATE audit SET actor='tester' WHERE event='requested'")
        self.gate._audit("operator", "approved_and_created_mock_issue", rid)
        self.assert_problem(rid, "audit_mismatch")
        self.db.execute("DELETE FROM audit")
        self.assertEqual(self.assert_problem(rid, "audit_mismatch")["events"], [])

    def test_early_unix_times_do_not_depend_on_local_ctime(self):
        for seconds in (-1, 0, 100):
            with self.subTest(seconds=seconds):
                self.now = seconds
                rid = self.request(True)
                receipt = check_receipt(self.gate, rid)
                self.assertEqual(receipt["status"], "ok")
                self.assertEqual([event["time"] for event in receipt["events"]], [seconds, seconds])

    def test_receipt_time_has_utc_fallback_when_local_out_of_range(self):
        class NoLocalTime(datetime):
            def astimezone(self, tz=None):
                raise OSError("local time out of range")

        with patch("agentgate.ledger._EPOCH", NoLocalTime(1970, 1, 1, tzinfo=timezone.utc)):
            self.assertEqual(receipt_time_label(-1), "1969-12-31 23:59:59 UTC")

    def test_malformed_events_are_not_forwarded_to_desktop(self):
        rid = self.request()
        for bad in ("not a date", float("inf"), 1e20, b"blob"):
            self.db.execute("UPDATE audit SET time=?", (bad,))
            self.assertEqual(self.assert_problem(rid, "audit_mismatch")["events"], [])
        self.db.execute("UPDATE audit SET time=?, event='unknown'", (self.now,))
        self.assertEqual(self.assert_problem(rid, "audit_mismatch")["events"], [])
