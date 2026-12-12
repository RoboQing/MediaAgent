"""Scripted OpenAI-compatible chat endpoint for the browser flows."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread


REPLY = "配置提案已生成。"
CONFIRMATION = "凭据已确认。"


def call(tool, **arguments):
    return {"tool_calls": [{"id": tool, "type": "function",
                            "function": {"name": tool, "arguments": json.dumps(arguments)}}]}


class Model:
    def __init__(self):
        self.release = Event()
        self.requests = []
        self.authorizations = []
        self.proposal = None

    def respond(self, body):
        self.requests.append(body)
        if [tool["function"]["name"] for tool in body.get("tools", [])] == ["check_connection"]:
            return call("check_connection")
        messages = body["messages"]
        results = [message for message in messages if message["role"] == "tool"]
        if self.proposal:
            if not results:
                return call("get_setup_proposal", proposal_id=self.proposal)
            return {"content": json.dumps({"reply": CONFIRMATION})}
        if not results:
            if not self.release.wait(30):
                raise TimeoutError("The test did not release the model")
            return call("setup_status")
        if results[-1]["tool_call_id"] == "setup_status":
            return call("propose_service", kind="qbittorrent", name="test", settings={"url": self.url})
        self.proposal = json.loads(results[-1]["content"])["id"]
        return {"content": json.dumps({"reply": REPLY})}


@contextmanager
def model_server(*, expected_key=None):
    model = Model()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            model.authorizations.append(self.headers.get("Authorization"))
            if self.path != "/v1/chat/completions":
                self.send_error(404)
                return
            if expected_key and self.headers.get("Authorization") != "Bearer " + expected_key:
                self.send_error(401)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            response = json.dumps({"choices": [{"message": model.respond(body)}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(response)))
            self.end_headers()
            self.wfile.write(response)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        model.url = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield model
        finally:
            model.release.set()
            server.shutdown()
            thread.join()
