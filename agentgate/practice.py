"""Frozen, read-only practice sets. Nothing here proposes or decides a request."""
from collections import Counter
from dataclasses import dataclass, replace
import json
import math

from .core import ACTION, REPO, digest, valid_text


TERMINAL = {
    "executed": ("operator", "approved_and_created_mock_issue"),
    "denied": ("operator", "denied"),
    "expired": ("broker", "expired"),
}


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


def _read_case(row):
    state = row["state"]
    if (state not in TERMINAL or row["events"] != 2
            or (row["sender"], row["first"]) != (row["agent"], "requested")
            or (row["actor"], row["last"]) != TERMINAL[state]):
        return None
    try:
        snap = json.loads(row["snapshot"])
        if (not isinstance(snap, dict)
                or digest(row["snapshot"]) != row["digest"]
                or (snap["agent"], snap["repo"], snap["op"]) != (row["agent"], REPO, ACTION)
                or not valid_text(snap["agent"], 100)
                or not valid_text(snap["title"], 100)
                or not valid_text(snap["body"], 2000, True)
                or not all(math.isfinite(row[k]) for k in ("start", "end", "expires"))):
            return None
    except (KeyError, ValueError, TypeError, RecursionError):
        return None
    return Case(Question(snap["agent"], snap["title"], snap["body"]), row["id"], state,
                row["submitted"], row["closed"], row["start"], row["end"], row["expires"])


def load_cases(gate):
    """One SQLite snapshot; inbox() and status() would expire pending requests."""
    with gate.lock:
        rows = gate.db.execute("""
            WITH recent AS (
                SELECT * FROM requests ORDER BY rowid DESC LIMIT 100
            ), bounds AS (
                SELECT request, count(*) AS events, min(seq) AS submitted, max(seq) AS closed
                FROM audit WHERE request IN (SELECT id FROM recent) GROUP BY request
            )
            SELECT r.*, b.events, b.submitted, b.closed, a.actor AS sender, a.event AS first,
                   a.time AS start, z.actor, z.event AS last, z.time AS end
            FROM recent r LEFT JOIN bounds b ON b.request = r.id
            LEFT JOIN audit a ON a.seq = b.submitted
            LEFT JOIN audit z ON z.seq = b.closed
            WHERE r.state != 'pending' ORDER BY b.submitted
        """).fetchall()

    history = [case for row in rows if (case := _read_case(row)) is not None]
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
    return tuple(deck), len(rows) - len(history)


def recap(cases, choices):
    """Only opposite *human* decisions enter the retry set."""
    labels = [case.compare(choice) for case, choice in zip(cases, choices, strict=True)]
    retry = tuple(case for case, label in zip(cases, labels) if label in ("本次更宽", "本次更严"))
    return Counter(labels), retry
