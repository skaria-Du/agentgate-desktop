"""CLI acceptance scenarios for the mock broker."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile

from .api import call, start
from .core import Gate, GateError, REPO, TTL
from .fixtures import DEFAULT_BODY, DEFAULT_TITLE, payload


def run_demo():
    with tempfile.TemporaryDirectory() as tmp:
        timebox = [1000.0]
        gate = Gate(Path(tmp) / "demo.sqlite", clock=lambda: timebox[0])
        server, tokens = start(gate, ("mock-agent", "second-agent"))
        port = server.server_port

        def agent(path, data=None, name="mock-agent"):
            return call(port, tokens[name], path, data)

        def review(rid):
            return next(r for r in gate.inbox() if r["id"] == rid)

        def try_approve(rid):
            try:
                result = gate.decide(rid, review(rid)["digest"], True)
            except GateError as error:
                return False, error.code
            return True, result["state"]

        findings = []

        def verify(label, actual, expect):
            findings.append({"case": label, "actual": actual, "expected": expect,
                             "pass": actual == expect})

        try:
            first = payload()
            status, req = agent("/v1/requests", first)
            rid = req["id"]
            verify("request queued", status, 202)
            verify("pending has no side effect", agent("/v1/issues")[1]["issues"], [])
            verify("no agent approval route", agent(f"/v1/requests/{rid}/approve", {})[0], 404)
            verify("other agent cannot see request", agent(f"/v1/requests/{rid}", name="second-agent")[0], 404)
            with ThreadPoolExecutor(max_workers=2) as pool:
                outcomes = list(pool.map(try_approve, (rid, rid)))
            decisions = sorted(state if ok else f"blocked:{state}" for ok, state in outcomes)
            verify("two racing approvals produce exactly one success",
                   decisions, ["blocked:executed", "executed"])
            verify("racing approval created one issue", len(agent("/v1/issues")[1]["issues"]), 1)
            verify("racing approval has one successful audit event",
                   sum(r["event"] == "approved_and_created_mock_issue" for r in gate.audit()), 1)
            verify("reused request nonce blocked", agent("/v1/requests", first)[0], 409)
            verify("same nonce with changed body blocked",
                   agent("/v1/requests", {**first, "body": "Different content"})[0], 409)
            verify("other destination blocked", agent("/v1/requests", payload(repo="other/repo"))[0], 403)
            _, mod = agent("/v1/requests", payload(body="Different content"))
            mid = mod["id"]
            verify("changed body needs separate approval", agent(f"/v1/requests/{mid}")[1]["state"], "pending")
            gate.decide(mid, review(mid)["digest"], False)
            verify("reviewer denial persists", agent(f"/v1/requests/{mid}")[1]["state"], "denied")
            _, exp = agent("/v1/requests", payload("This request will expire"))
            timebox[0] += TTL
            verify("expiry at exact boundary", try_approve(exp["id"])[1], "expired")
            verify("only the originally approved payload exists", agent("/v1/issues")[1]["issues"], [
                {"id": 1, "repo": REPO, "title": DEFAULT_TITLE, "body": DEFAULT_BODY}])
            verify("audit does not contain credentials", tokens["mock-agent"] in json.dumps(gate.audit()), False)
        finally:
            server.shutdown()
            server.server_close()
            gate.close()
        print(json.dumps({"mock_only": True, "verification": findings}, ensure_ascii=True, indent=2))
        return int(not all(r["pass"] for r in findings))
