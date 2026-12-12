"""A fresh WebUI and state directory for one browser flow."""

import ipaddress
import re
import socket
import subprocess
import threading
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn

from mediaagent.app.service import Service
from mediaagent.interfaces.web.server import create_app


def private_ipv4():
    # Linux NAS hosts may only assign a private address to a bridge or VPN interface.
    try:
        addresses = subprocess.check_output(["hostname", "-I"], text=True, stderr=subprocess.DEVNULL).split()
    except (OSError, subprocess.CalledProcessError):
        addresses = socket.gethostbyname_ex(socket.gethostname())[2]
    networks = [ipaddress.ip_network(cidr) for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")]
    return next((value for value in addresses if any(ipaddress.ip_address(value) in net for net in networks)), None)


def startup_code(records):
    codes = [match[1] for record in records if (match := re.fullmatch(
        r"设置码 / WebUI setup code: ([2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4})", record.getMessage()))]
    if len(codes) != 1:
        raise AssertionError(f"Expected one setup code at startup, found {len(codes)}")
    return codes[0]


def make_service(directory, port, model_url=None, web_settings="", *, integrations=None, host="127.0.0.1"):
    config = Path(directory, "config.toml")
    intelligence = (f'[intelligence]\ndefault = "test"\n[intelligence.backends.test]\ntype = "model_api"\n'
                    f'provider = "ollama"\nmodel = "test"\nurl = "{model_url}/v1"\n') if model_url else ""
    config.write_text(f'[web]\nbind = "{host}"\nport = {port}\nallow_insecure_http = true\n'
                      + web_settings + intelligence, encoding="utf-8")
    return Service.from_file(config, integrations=integrations if integrations is not None else object())


@contextmanager
def live_server(model_url=None, web_settings="", *, service_factory=None, host="127.0.0.1"):
    ready = threading.Event()

    class Server(uvicorn.Server):
        async def startup(self, sockets=None):
            await super().startup(sockets=sockets)
            ready.set()

    with TemporaryDirectory() as directory, socket.socket() as sock:
        sock.bind((host, 0))
        host, port = sock.getsockname()
        service = (service_factory(directory, port, model_url, web_settings) if service_factory else
                   make_service(directory, port, model_url, web_settings, host=host))
        server = Server(uvicorn.Config(create_app(service), host=host, port=port, lifespan="on",
                                       proxy_headers=False, log_config=None, access_log=False))

        def serve():
            try:
                server.run(sockets=[sock])
            finally:
                ready.set()  # Wake the caller on startup failure too.

        thread = threading.Thread(target=serve, name="browser-test-webui", daemon=True)
        thread.start()
        try:
            if not ready.wait(timeout=15) or not server.started:
                raise RuntimeError("WebUI failed to start its test listener")
            yield service, f"http://{host}:{port}"
        finally:
            server.should_exit = True
            thread.join(timeout=15)
            if thread.is_alive():
                raise RuntimeError("WebUI thread did not exit")
