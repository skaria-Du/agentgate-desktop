import unittest

from agentgate.core import Gate, TTL
from agentgate.fixtures import payload
from agentgate.ledger import check_receipt
from agentgate.practice import Question, load_cases, recap


class PracticeTests(unittest.TestCase):
    def setUp(self):
        self.now = 100.0
        self.gate = Gate(":memory:", clock=lambda: self.now)
        self.addCleanup(self.gate.close)

    def submit(self, body, agent="mock-agent", title="Title"):
        return self.gate.propose(agent, payload(title, body))["id"]

    def decide(self, rid, allow):
        item = next(i for i in self.gate.inbox() if i["id"] == rid)
        self.gate.decide(rid, item["digest"], allow)

    def test_read_only_even_if_a_pending_request_is_overdue(self):
        self.assertEqual(load_cases(self.gate), ((), 0))
        self.decide(self.submit("closed"), True)
        self.submit("overdue")
        self.now += TTL + 10
        count = self.gate.db.total_changes
        self.gate.db.execute("PRAGMA query_only=ON")
        deck, omitted = load_cases(self.gate)
        self.assertEqual(omitted, 0)
        self.assertEqual([c.question for c in deck], [Question("mock-agent", "Title", "closed")])
        self.assertEqual(self.gate.db.total_changes, count)
        self.assertEqual(self.gate.audit()[0]["event"], "requested")

    def test_prior_is_latest_decision_before_submission_even_with_tied_clocks(self):
        first = self.submit("first")
        later = self.submit("later")
        self.decide(later, True)
        middle = self.submit("middle")
        self.decide(first, False)
        self.decide(self.submit("other agent", agent="another"), True)
        self.decide(self.submit("other title", title="Other"), True)
        last = self.submit("last")
        self.decide(middle, False)
        self.decide(last, True)
        deck, _ = load_cases(self.gate)
        self.assertEqual([c.question.prior_body for c in deck], [None, None, "later", None, None, "first"])
        self.assertEqual(deck[2].question, Question("mock-agent", "Title", "middle", "later"))

    def test_expiry_is_not_refusal_and_only_opposites_retry(self):
        self.submit("expired")
        self.now += TTL + 17
        for n, allow in enumerate((True, False, True, False)):
            self.decide(self.submit(str(n)), allow)
        deck, _ = load_cases(self.gate)
        self.assertIn("17.0 秒记录过期", deck[0].timing())
        self.assertIsNone(deck[1].question.prior_body)
        counts, retry = recap(deck, ["denied", "denied", "executed", "executed", None])
        self.assertEqual(counts, {"到期未决": 1, "本次更严": 1, "本次更宽": 1, "一致": 1, "跳过": 1})
        self.assertEqual(retry, deck[1:3])
        self.assertEqual(recap(retry, ["executed", "denied"])[1], ())

    def test_incomplete_or_unreadable_history_is_excluded_not_repaired(self):
        for name in ("missing", "broken", "clean"):
            self.decide(self.submit(name), True)
        self.gate.db.execute("DELETE FROM audit WHERE seq=1")
        self.gate.db.execute("UPDATE requests SET snapshot='?' WHERE rowid=2")
        before = self.gate.db.total_changes
        deck, omitted = load_cases(self.gate)
        self.assertEqual(omitted, 2)
        self.assertEqual([c.question for c in deck], [Question("mock-agent", "Title", "clean")])
        self.assertEqual(self.gate.db.total_changes, before)

    def test_inconsistent_issue_is_neither_a_card_nor_a_prior(self):
        first = self.submit("v1")
        self.decide(first, True)
        self.decide(self.submit("v2"), False)
        self.submit("v3")
        self.now += TTL
        self.gate.inbox()
        db = self.gate.db
        db.execute("UPDATE issues SET title='Fixture discrepancy' WHERE request=?", (first,))
        self.assertEqual(check_receipt(self.gate, first)["problems"], ["issue_mismatch"])

        before = db.total_changes
        db.execute("PRAGMA query_only=ON")
        statements = []
        db.set_trace_callback(statements.append)
        deck, excluded = load_cases(self.gate)
        self.assertEqual(len(statements), 1)
        self.assertEqual(db.total_changes, before)
        self.assertEqual(excluded, 1)
        self.assertEqual([(c.question.body, c.question.prior_body) for c in deck],
                         [("v2", None), ("v3", "v2")])
        counts, retry = recap(deck, [None, "denied"])
        self.assertEqual(counts, {"跳过": 1, "到期未决": 1})
        self.assertEqual(retry, ())

    def test_earlier_consistent_prior_survives_exclusion(self):
        self.decide(self.submit("old"), True)
        bad = self.submit("unmatched")
        self.decide(bad, False)
        self.decide(self.submit("new"), True)
        self.gate.db.execute("UPDATE requests SET nonce='different' WHERE id=?", (bad,))
        self.assertEqual(check_receipt(self.gate, bad)["problems"], ["binding_mismatch"])
        deck, excluded = load_cases(self.gate)
        self.assertEqual(excluded, 1)
        self.assertEqual([c.question.body for c in deck], ["old", "new"])
        self.assertEqual(deck[-1].question.prior_body, "old")

    def test_deck_is_bounded_and_frozen(self):
        for n in range(13):
            self.decide(self.submit(str(n)), True)
        deck, _ = load_cases(self.gate)
        self.decide(self.submit("after opening"), False)
        self.assertEqual(len(deck), 12)
        self.assertEqual(deck[0].question.prior_body, "0")
        self.assertEqual(deck[-1].question.body, "12")
