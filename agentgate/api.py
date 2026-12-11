from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import re
import secrets
import threading
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, ProxyHandler, build_opener

from .core import GateError, REPO


def start(gate, names=("mock-agent",)):
    tokens = {name: secrets.token_urlsafe(32) for name in names}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def setup(self):
            super().setup()
            self.connection.settimeout(3)

        def result(self, code, data):
            body = json.dumps(data, ensure_ascii=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def handle_request(self, method):
            try:
                allowed_host = f"127.0.0.1:{self.server.server_port}"
                if self.headers.get_all("Host") != [allowed_host] or "Origin" in self.headers:
                    raise GateError(403, "local_client_only")
                auth = self.headers.get("Authorization", "")
                agent = next((name for name, token in tokens.items()
                              if hmac.compare_digest(auth.encode("latin1"), ("Bearer " + token).encode())), None)
                if agent is None:
                    raise GateError(401, "invalid_agent_token")
                parts = urlsplit(self.path)
                if parts.scheme or parts.netloc or parts.query or parts.fragment:
                    raise GateError(400, "invalid_path")
                if method == "GET" and parts.path == "/v1/issues":
                    data = {"issues": gate.issues(REPO)}
                elif method == "GET" and re.fullmatch(r"/v1/requests/[a-f0-9]{32}", parts.path):
                    data = gate.status(agent, parts.path.split("/")[-1])
                elif method == "POST" and parts.path == "/v1/requests":
                    if self.headers.get("Transfer-Encoding") or self.headers.get_content_type() != "application/json":
                        raise GateError(415, "expected_json")
                    lengths = self.headers.get_all("Content-Length", [])
                    if len(lengths) != 1 or not re.fullmatch("[0-9]{1,5}", lengths[0]):
                        raise GateError(400, "invalid_length")
                    length = int(lengths[0])
                    if not 0 < length <= 32768:
                        raise GateError(413, "body_limit")
                    def strict_object(pairs):
                        out = {}
                        for k, v in pairs:
                            if k in out:
                                raise ValueError("duplicate JSON field")
                            out[k] = v
                        return out
                    payload = json.loads(self.rfile.read(length).decode("utf-8"),
                                         object_pairs_hook=strict_object)
                    data = gate.propose(agent, payload)
                    self.result(202, data)
                    return
                else:
                    raise GateError(404, "no_such_agent_route")
                self.result(200, data)
            except GateError as e:
                self.result(e.status, {"error": e.code})
            except (ValueError, UnicodeError, RecursionError):
                self.result(400, {"error": "invalid_json_or_path"})
            except (TimeoutError, BrokenPipeError, ConnectionResetError):
                self.close_connection = True

        def do_GET(self):
            self.handle_request("GET")
        def do_POST(self):
            self.handle_request("POST")

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, tokens


def call(port, token, path, payload=None):
    req = Request(f"http://127.0.0.1:{port}{path}",
                  data=None if payload is None else json.dumps(payload).encode("utf-8"),
                  headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    opener = build_opener(ProxyHandler({}))
    try:
        with opener.open(req, timeout=4) as resp:
            return resp.status, json.load(resp)
    except HTTPError as resp:
        with resp:
            return resp.code, json.load(resp)
