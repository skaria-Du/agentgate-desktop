import unittest
from agentgate.ui import STATES, receipt_state
from agentgate.appearance import PALETTES


def luminance(hex_value):
    nums = [int(hex_value[n:n+2], 16) / 255 for n in (1, 3, 5)]
    linear = [x / 12.92 if x <= .04045 else ((x + .055) / 1.055) ** 2.4 for x in nums]
    return sum(a * b for a, b in zip(linear, (.2126, .7152, .0722)))


def contrast(a, b):
    low, high = sorted((luminance(a), luminance(b)))
    return (high + .05) / (low + .05)


class ReviewViewTest(unittest.TestCase):
    def test_expiry_disables_both_decisions_at_deadline(self):
        item = {"expires": 90, "state": "pending"}
        self.assertEqual(receipt_state(item, 89.9), ("pending", 1))
        self.assertEqual(receipt_state(item, 90), ("expired", 0))
        self.assertEqual(receipt_state(item, 91), ("expired", 0))

    def test_terminal_state_never_looks_editable(self):
        for terminal in ("executed", "expired", "denied"):
            self.assertEqual(receipt_state({"expires": 90, "state": terminal}, 30), (terminal, 0))
        self.assertEqual(receipt_state(None, 0), (None, 0))

    def test_important_text_colors_meet_4_5_to_1(self):
        for style, P in PALETTES.items():
            pairs = [(P["ink"], P["paper"]), (P["muted"], P["paper"]),
                     (P["muted"], P["tint"]), (P["ink"], P["tint"]),
                     (P["nav_text"], P["nav"]),
                     (P["nav_mute"], P["nav"]), ("#FFFFFF", P["choose"]),
                     ("#FFFFFF", P["accent"]), (P["muted"], P["chrome"]),
                     (P["ink"], P["alt_hover"]), (P["danger"], P["danger_bg"])]
            pairs.extend((P[fg], P[bg]) for _, fg, bg in STATES.values())
            for fg, bg in pairs:
                with self.subTest(theme=style, fg=fg, bg=bg):
                    self.assertGreaterEqual(contrast(fg, bg), 4.5)
