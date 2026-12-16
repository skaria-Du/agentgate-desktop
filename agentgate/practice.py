"""Frozen, read-only practice sets. Nothing here proposes or decides a request."""
from collections import Counter
from dataclasses import dataclass, replace
import math

from .core import valid_text
from .ledger import checked_history


@dataclass(frozen=True)
class Question:
    # Deliberately excludes the id, original decision, issue, times and audit.
    agent: str
    title: str
    body: str
    prior_body: str | None = None


@dataclass(frozen=True)
class Case:
    question: Question
    request: str
    outcome: str
    submitted: int
    closed: int
    start: float
    end: float
    expires: float

    def timing(self):
        if self.end < self.start or self.expires < self.start:
            return "时间记录不可比，无法计算耗时。"
        if self.outcome == "expired":
            if self.end < self.expires:
                return "时间记录不可比，无法计算耗时。"
            return (f"提交后 {self.expires - self.start:.1f} 秒到期，"
                    f"再过 {self.end - self.expires:.1f} 秒记录过期。没有人工决定。")
        return f"提交至处理记录相隔 {self.end - self.start:.1f} 秒。"

    def compare(self, choice):
        if self.outcome == "expired":
            return "到期未决"
        if choice is None:
            return "跳过"
        if choice == self.outcome:
            return "一致"
        return "本次更宽" if choice == "executed" else "本次更严"


def load_cases(gate):
    """One SQLite snapshot; inbox() and status() would expire pending requests."""
    history = []
    excluded = 0
    for row in checked_history(gate, limit=100):
        if (row is None or not valid_text(row["agent"], 100)
                or not isinstance(row["expires"], (int, float)) or not math.isfinite(row["expires"])):
            excluded += 1
            continue
        question = Question(row["agent"], row["title"], row["body"])
        history.append(Case(question, row["id"], row["state"], row["submitted"], row["closed"],
                            row["start"], row["end"], row["expires"]))
    history.sort(key=lambda case: case.submitted)
    deck = []
    for case in history[-12:]:
        # Chronology is the committed event order, even for tied wall clocks.
        q = case.question
        prior = max((p for p in history if p.closed < case.submitted and p.outcome != "expired"
                     and p.question.agent == q.agent and p.question.title == q.title),
                    key=lambda p: p.closed, default=None)
        if prior is not None:
            case = replace(case, question=replace(q, prior_body=prior.question.body))
        deck.append(case)
    return tuple(deck), excluded


def recap(cases, choices):
    """Only opposite *human* decisions enter the retry set."""
    labels = [case.compare(choice) for case, choice in zip(cases, choices, strict=True)]
    retry = tuple(case for case, label in zip(cases, labels) if label in ("本次更宽", "本次更严"))
    return Counter(labels), retry
