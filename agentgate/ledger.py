"""Read-only consistency checks for the local mock ledger, not a signature."""

from datetime import datetime
import json
import re

from .core import ACTION, REPO, canonical, digest, valid_text


_TERMINAL = {
    "pending": None,
    "denied": ("operator", "denied"),
    "expired": ("broker", "expired"),
    "executed": ("operator", "approved_and_created_mock_issue"),
}


def _snapshot(raw):
    if not isinstance(raw, str) or not raw.isascii():
        return None
    try:
        data = json.loads(raw)
        if not isinstance(data, dict) or set(data) != {"agent", "op", "repo", "nonce", "title", "body"}:
            return None
        if (not all(isinstance(value, str) for value in data.values())
                or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", data["nonce"])
                or not valid_text(data["title"], 100) or not valid_text(data["body"], 2000, True)
                or canonical(data) != raw):
            return None
    except (ValueError, RecursionError):
        return None
    return data


def _event_projection(rows, agent):
    events = []
    malformed = False
    for entry in rows:
        if entry["seq"] is None:
            continue
        pair = (entry["actor"], entry["event"])
        if pair != (agent, "requested") and pair not in _TERMINAL.values():
            malformed = True
            continue
        try:
            datetime.fromtimestamp(entry["time"]).astimezone()
        except (ValueError, TypeError, OverflowError, OSError):
            malformed = True
            continue
        events.append({key: entry[key] for key in ("time", "actor", "event")})
    return events, malformed


def check_receipt(gate, rid):
    """Compare one stored request, its ordered events and its local effect.

    A consistent pending receipt says nothing about whether it can be used
    now. Reading it never advances expiry or grants authority.
    """
    # Join by request alone: a stray issue must be visible even if the
    # request does not point back to it. A single SELECT sees one snapshot.
    with gate.lock:
        rows = gate.db.execute("""
            SELECT r.agent, r.nonce, r.snapshot, r.digest, r.state, r.issue,
                   i.id AS created, i.repo, i.title, i.body,
                   a.seq, a.time, a.actor, a.event
            FROM requests AS r
            LEFT JOIN issues AS i ON i.request = r.id
            LEFT JOIN audit AS a ON a.request = r.id
            WHERE r.id = ? ORDER BY a.seq
        """, (rid,)).fetchall()
    if not rows:
        return {"id": rid, "agent": None, "state": None, "repo": None,
                "issue": None, "events": [], "status": "not_found", "problems": []}

    row = rows[0]
    problems = []
    raw = row["snapshot"]
    data = _snapshot(raw)
    if data is None:
        problems.append("invalid_snapshot")
    if not isinstance(raw, str) or not raw.isascii() or digest(raw) != row["digest"]:
        problems.append("digest_mismatch")
    agent = row["agent"] if valid_text(row["agent"], 128) else None
    if agent is None or (data and (data["agent"], data["nonce"], data["op"], data["repo"]) != (
            agent, row["nonce"], ACTION, REPO)):
        problems.append("binding_mismatch")

    state = row["state"]
    expected = [(agent, "requested")]
    if state not in _TERMINAL:
        state = None
        problems.append("invalid_state")
    elif _TERMINAL[state]:
        expected.append(_TERMINAL[state])

    events, malformed = _event_projection(rows, agent)
    if malformed or [(e["actor"], e["event"]) for e in events] != expected:
        problems.append("audit_mismatch")

    if state == "executed":
        if (row["created"] is None or row["created"] != row["issue"]
                or (data and any(row[k] != data[k] for k in ("repo", "title", "body")))):
            problems.append("issue_mismatch")
    elif row["created"] is not None or row["issue"] is not None:
        problems.append("issue_mismatch")

    return {"id": rid, "agent": agent, "state": state,
            "repo": REPO if data and data["repo"] == REPO else None,
            "issue": None if problems else row["issue"], "events": events,
            "status": "mismatch" if problems else "ok", "problems": problems}
