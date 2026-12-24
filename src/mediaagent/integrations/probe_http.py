"""Time-bound setup requests, including DNS, header parsing and error bodies."""

import json
import subprocess
import sys
import time

from urllib.request import ProxyHandler, build_opener

from ..errors import AgentError
from ..i18n import language, msg, use_language
from .http import HTTP, NoRedirect


PROBE_TIMEOUT = 20


class ProbeHTTP(HTTP):
    def __init__(self, url, timeout, *, direct=False):
        self.direct = direct
        timeout = min(timeout, PROBE_TIMEOUT)
        self.deadline = time.monotonic() + timeout
        super().__init__(url, timeout)

    def request(self, path, query=None, data=None, headers=None, method=None):
        # urllib socket timeouts reset on each read. A disposable process lets the
        # caller stop even a stalled resolver or a peer that trickles headers.
        args = {"language": language(), "url": self.url, "path": path, "query": query,
                "data": data.decode() if data else None, "headers": headers, "method": method,
                "direct": self.direct, "timeout": self.timeout, "limit": self.response_limit}
        command = [sys.executable, "-m", "mediaagent.integrations.probe_http"]
        payload = json.dumps(args).encode()
        if time.monotonic() >= self.deadline:
            raise AgentError("remote_unavailable", msg("provider_model_timeout"))
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
            try:
                output, _ = process.communicate(payload, timeout=max(0, self.deadline - time.monotonic()))
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise AgentError("remote_unavailable", msg("provider_model_timeout")) from None
        if process.returncode or not output:
            raise AgentError("remote_unavailable", msg("provider_model_request"))
        status, _, body = output.partition(b"\n")
        if status:
            detail = json.loads(status)
            error = AgentError(detail["code"], detail["message"])
            error.http_status, error.model_error = detail["http_status"], detail["model_error"]
            raise error
        self.response_size = len(body)
        return body


def serve_request():
    args = json.load(sys.stdin.buffer)
    client = HTTP(args.pop("url"), args.pop("timeout"))
    if args.pop("direct", False):
        client.opener = build_opener(ProxyHandler({}), NoRedirect())
    client.response_limit = args.pop("limit")
    if args["data"] is not None:
        args["data"] = args["data"].encode()
    try:
        with use_language(args.pop("language", "zh")):
            body = client.request(**args)
    except AgentError as exc:
        status = {"code": exc.code, "message": str(exc), "http_status": getattr(exc, "http_status", None),
                  "model_error": getattr(exc, "model_error", None)}
        sys.stdout.buffer.write(json.dumps(status).encode() + b"\n")
    else:
        sys.stdout.buffer.write(b"\n")
        sys.stdout.buffer.write(body)


if __name__ == "__main__":
    serve_request()
