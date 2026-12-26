import unittest

from agentgate.ui import QUEUE_ORDERS, queue_rows


class QueueProjection(unittest.TestCase):
    def setUp(self):
        self.closed = dict(id="1ABCD", title="Café approved", state="executed", expires=3)
        self.soon = dict(id="23DEF", title="cafÉ soon", state="pending", expires=5)
        self.later = dict(id="3FBAA", title="Different" + "x" * 50 + "%_ end", state="pending", expires=12)
        self.items = [self.later, self.soon, self.closed]

    def test_matches_title_and_id_as_literal_text(self):
        self.assertEqual(queue_rows(self.items, " CAFÉ "), [self.soon, self.closed])
        self.assertEqual(queue_rows(self.items, "1ab"), [self.closed])
        self.assertEqual(queue_rows(self.items, "%_ end"), [self.later])
        self.assertFalse(queue_rows(self.items, "xxx missing"))

    def test_intersection_and_sort_preserve_source(self):
        self.assertEqual(queue_rows(self.items, "CAFÉ", "待审"), [self.soon])
        self.assertEqual(queue_rows(self.items, order=QUEUE_ORDERS[1]), list(reversed(self.items)))
        self.assertEqual(queue_rows(self.items, order=QUEUE_ORDERS[2]), [self.soon, self.later, self.closed])
        self.assertEqual(self.items, [self.later, self.soon, self.closed])
