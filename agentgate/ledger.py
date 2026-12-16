"""Read-only consistency checks for the local mock ledger, not a signature."""

from datetime import datetime, timedelta, timezone
from itertools import groupby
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


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _utc_time(seconds):
    # Validate in UTC without the platform C localtime range (notably on Windows).
    return _EPOCH + timedelta(seconds=seconds)


def receipt_time_label(seconds):
    utc = _utc_time(seconds)
    try:
        return utc.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (ValueError, OverflowError, OSError):
        return utc.isoformat(sep=" ", timespec="seconds").replace("+00:00", " UTC")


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
            _utc_time(entry["time"])
        except (ValueError, TypeError, OverflowError, OSError):
            malformed = True
            continue
        events.append({key: entry[key] for key in ("time", "actor", "event")})
    return events, malformed


# Join by request alone so a stray issue is visible even without a link back.
_RECEIPT_ROWS = """
    SELECT r.id, r.agent, r.nonce, r.snapshot, r.digest, r.state, r.issue, r.expires,
           i.id AS created, i.repo, i.title, i.body,
           a.seq, a.time, a.actor, a.event
    FROM {source} AS r
    LEFT JOIN issues AS i ON i.request = r.id
    LEFT JOIN audit AS a ON a.request = r.id
"""


def check_receipt(gate, rid):
    """Check stored data only. A consistent pending receipt need not be usable."""
    sql = _RECEIPT_ROWS.format(source="requests") + " WHERE r.id = ? ORDER BY a.seq"
    with gate.lock:
        rows = gate.db.execute(sql, (rid,)).fetchall()
    if not rows:
        return {"id": rid, "agent": None, "state": None, "repo": None,
                "issue": None, "events": [], "status": "not_found", "problems": []}
    receipt, _ = _inspect(rows)
    return receipt


def checked_history(gate, limit):
    """Yield closed records from one read, or None once per inconsistent request."""
    sql = """
        WITH recent AS (SELECT * FROM requests ORDER BY rowid DESC LIMIT ?)
    """ + _RECEIPT_ROWS.format(source="recent") + """
        WHERE r.state != 'pending' ORDER BY r.id, a.seq
    """
    with gate.lock:
        rows = gate.db.execute(sql, (limit,)).fetchall()
    for rid, group in groupby(rows, key=lambda row: row["id"]):
        entries = list(group)
        receipt, data = _inspect(entries)
        if receipt["status"] != "ok":
            yield None
            continue
        first, last = entries
        yield {"id": rid, "agent": receipt["agent"], "state": receipt["state"],
               "title": data["title"], "body": data["body"],
               "submitted": first["seq"], "closed": last["seq"],
               "start": first["time"], "end": last["time"], "expires": first["expires"]}


def _inspect(rows):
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

    receipt = {
        "id": row["id"], "agent": agent, "state": state,
        "repo": REPO if data and data["repo"] == REPO else None,
        "issue": None if problems else row["issue"], "events": events,
        "status": "mismatch" if problems else "ok", "problems": problems,
    }
    return receipt, data if not problems else None
