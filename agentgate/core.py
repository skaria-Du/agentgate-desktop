from contextlib import contextmanager
from hashlib import sha256
import hmac
import json
from pathlib import Path
import re
import sqlite3
import threading
import time
import unicodedata
import uuid

REPO = "demo/agentgate"
ACTION = "issue.create"
TTL = 90


class GateError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status = status
        self.code = code


def canonical(obj):
    return json.dumps(obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"))


def digest(text):
    return sha256(text.encode("ascii")).hexdigest()


def valid_text(value, limit, allow_lines=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        return False
    return all(
        unicodedata.category(c) not in {"Cc", "Cf", "Cs", "Zl", "Zp"}
        or (allow_lines and c == "\n") for c in value
    )


class Gate:
    def __init__(self, path: Path, clock=time.time):
        self.clock = clock
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS requests (
          id TEXT PRIMARY KEY, agent TEXT NOT NULL, nonce TEXT NOT NULL,
          snapshot TEXT NOT NULL, digest TEXT NOT NULL, expires REAL NOT NULL,
          state TEXT NOT NULL, issue INTEGER, UNIQUE (agent, nonce)
        );
        CREATE TABLE IF NOT EXISTS issues (
          id INTEGER PRIMARY KEY, request TEXT NOT NULL UNIQUE,
          repo TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS audit (
          seq INTEGER PRIMARY KEY, time REAL NOT NULL,
          actor TEXT NOT NULL, event TEXT NOT NULL, request TEXT NOT NULL
        );
        """)

    @contextmanager
    def tx(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise

    def close(self):
        with self.lock:
            self.db.close()

    def _audit(self, actor, event, rid):
        self.db.execute("INSERT INTO audit(time, actor, event, request) VALUES(?,?,?,?)",
                        (self.clock(), actor, event, rid))

    def _fetch(self, rid):
        row = self.db.execute("SELECT * FROM requests WHERE id=?", (rid,)).fetchone()
        if row is None:
            raise GateError(404, "not_found")
        return row

    def _expire(self):
        for row in self.db.execute(
            "SELECT id FROM requests WHERE state='pending' AND expires<=?", (self.clock(),)
        ).fetchall():
            self.db.execute("UPDATE requests SET state='expired' WHERE id=?", (row["id"],))
            self._audit("broker", "expired", row["id"])

    @staticmethod
    def _review(row):
        return {"id": row["id"], "expires": row["expires"], "state": row["state"],
                "digest": row["digest"], "issue": row["issue"], **json.loads(row["snapshot"])}

    def propose(self, agent, payload):
        if not isinstance(payload, dict) or set(payload) != {"op", "repo", "title", "body", "nonce"}:
            raise GateError(400, "invalid_fields")
        if payload["op"] != ACTION or payload["repo"] != REPO:
            raise GateError(403, "outside_scope")
        nonce = payload["nonce"]
        if not isinstance(nonce, str) or not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", nonce):
            raise GateError(400, "invalid_nonce")
        if not valid_text(payload["title"], 100) or not valid_text(payload["body"], 2000, True):
            raise GateError(400, "invalid_title_or_body")
        rid = uuid.uuid4().hex
        snap = canonical({"agent": agent, **payload})
        with self.tx():
            self._expire()
            if self.db.execute("SELECT 1 FROM requests WHERE agent=? AND nonce=?", (agent, nonce)).fetchone():
                raise GateError(409, "nonce_already_used")
            count = self.db.execute("SELECT count(*) FROM requests WHERE agent=? AND state='pending'",
                                    (agent,)).fetchone()[0]
            if count >= 12:
                raise GateError(429, "pending_limit")
            self.db.execute(
                "INSERT INTO requests VALUES(?,?,?,?,?,?,'pending',NULL)",
                (rid, agent, nonce, snap, digest(snap), self.clock() + TTL),
            )
            self._audit(agent, "requested", rid)
            return {"id": rid, "state": "pending"}

    def status(self, agent, rid):
        with self.tx():
            self._expire()
            row = self._fetch(rid)
            if row["agent"] != agent:
                raise GateError(404, "not_found")
            return {"id": rid, "state": row["state"], "issue": row["issue"]}

    def inbox(self):
        with self.tx():
            self._expire()
            return [self._review(row) for row in self.db.execute(
                "SELECT * FROM requests ORDER BY rowid DESC LIMIT 100"
            ).fetchall()]

    def decide(self, rid, reviewed_digest, approve):
        # Operator-only Python method; there is intentionally no matching HTTP route.
        # Expiry updates are committed even when review fails.
        error = None
        result = None
        with self.tx():
            self._expire()
            row = self._fetch(rid)
            snap = row["snapshot"]
            if row["state"] != "pending":
                error = GateError(409, row["state"])
            elif not hmac.compare_digest(digest(snap), row["digest"]) or not hmac.compare_digest(
                digest(snap), reviewed_digest
            ):
                error = GateError(409, "review_changed")
            else:
                payload = json.loads(snap)
                if payload["op"] != ACTION or payload["repo"] != REPO or payload["agent"] != row["agent"]:
                    error = GateError(403, "outside_scope")
                elif not approve:
                    self.db.execute("UPDATE requests SET state='denied' WHERE id=?", (rid,))
                    self._audit("operator", "denied", rid)
                    result = {"state": "denied", "issue": None}
                else:
                    cur = self.db.execute("INSERT INTO issues(request, repo, title, body) VALUES(?,?,?,?)",
                                          (rid, payload["repo"], payload["title"], payload["body"]))
                    issue = cur.lastrowid
                    self.db.execute("UPDATE requests SET state='executed', issue=? WHERE id=?", (issue, rid))
                    self._audit("operator", "approved_and_created_mock_issue", rid)
                    result = {"state": "executed", "issue": issue}
        if error:
            raise error
        return result

    def receipt(self, rid):
        """Read one local audit receipt without changing its request."""
        with self.lock:
            rows = self.db.execute("""
                SELECT r.id, r.agent, r.state, r.snapshot, i.id AS issue,
                       a.time, a.actor, a.event
                FROM requests AS r
                LEFT JOIN issues AS i ON i.request = r.id AND i.id = r.issue
                LEFT JOIN audit AS a ON a.request = r.id
                WHERE r.id = ? ORDER BY a.seq
            """, (rid,)).fetchall()
        if not rows:
            raise GateError(404, "not_found")
        row = rows[0]
        return {
            "id": row["id"], "agent": row["agent"], "state": row["state"],
            "repo": json.loads(row["snapshot"])["repo"],
            "issue": row["issue"] if row["state"] == "executed" else None,
            "events": [{"time": e["time"], "actor": e["actor"], "event": e["event"]}
                       for e in rows if e["event"] is not None],
        }

    def issues(self, repo=REPO):
        if repo != REPO:
            raise GateError(403, "outside_scope")
        with self.lock:
            return [dict(r) for r in self.db.execute(
                "SELECT id, repo, title, body FROM issues WHERE repo=? ORDER BY id DESC LIMIT 50", (repo,)
            ).fetchall()]

    def audit(self, request_id=None):
        with self.lock:
            if request_id is None:
                rows = self.db.execute(
                    "SELECT time,actor,event,request FROM audit ORDER BY seq DESC LIMIT 50"
                )
            else:
                rows = self.db.execute(
                    "SELECT time,actor,event,request FROM audit WHERE request=? ORDER BY seq",
                    (request_id,),
                )
            return [dict(row) for row in rows]
