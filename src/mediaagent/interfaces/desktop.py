"""Local WebUI, worker and tray for a single user profile."""

import argparse
from contextlib import closing, contextmanager, ExitStack
import errno
from http.client import HTTPConnection
import json
import locale
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import webbrowser

from ..app.service import Service
from ..errors import AgentError
from ..i18n import cli_language, language, msg, use_language


HOST = "127.0.0.1"
OPEN_REQUEST = "desktop:open"


def data_directory():
    if sys.platform == "win32":
        base = Path(os.environ["LOCALAPPDATA"])
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support"
    else:
        base = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share")
    return base / "MediaAgent"


def desktop_language(preference="auto"):
    if preference != "auto" or any(os.environ.get(k) for k in ("LC_ALL", "LC_MESSAGES", "LANG")):
        return cli_language(preference)
    # Launching from Explorer or Finder need not populate shell locale variables.
    if sys.platform == "win32":
        import ctypes
        system = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    elif sys.platform == "darwin":
        from Foundation import NSLocale
        system = NSLocale.preferredLanguages()[0]
    else:
        system = locale.getlocale()[0] or ""
    return cli_language(env={"LANG": system})


def bind_local(listener, port):
    # Hand the bound socket to Uvicorn. Probing and then rebinding leaves a race.
    if sys.platform == "win32":
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        listener.bind((HOST, port))
    except OSError as exc:
        if exc.errno not in (errno.EADDRINUSE, errno.EACCES):
            raise
        listener.bind((HOST, 0))
    return listener.getsockname()[1]


class Desktop:
    def __init__(self, service, port):
        self.service = service
        self.port = port
        self.url = f"http://{HOST}:{port}/"
        self.setup_code = None
        self.stop = Event()
        self.first_round = Event()
        self.worker_failed = False
        self.last_request = service.store.recall(OPEN_REQUEST)

    def set_code(self, code):
        self.setup_code = code

    def run_worker(self):
        while not self.stop.is_set():
            try:
                self.service.invoke("run_worker_once", {}, interface="desktop")
            except Exception:
                # The shared service audits failures. Do not send exception text to the tray.
                self.worker_failed = True
                return
            finally:
                self.first_round.set()
            self.stop.wait(5)

    def reopen_requested(self):
        request = self.service.store.recall(OPEN_REQUEST)
        if request == self.last_request:
            return False
        self.last_request = request
        return True

    def smoke_check(self):
        if not self.first_round.wait(30) or self.worker_failed:
            raise RuntimeError(msg("desktop_worker_failed"))
        for path in ("/healthz", "/api/auth/state", "/", "/static/app.js"):
            with closing(HTTPConnection(HOST, self.port, timeout=10)) as connection:
                connection.request("GET", path)
                response = connection.getresponse()
                content = response.read()
                if response.status != 200 or not content:
                    raise RuntimeError(msg("desktop_failed"))
                if path == "/api/auth/state":
                    required = json.loads(content)["setup_code_required"]
                    if required != bool(self.setup_code):
                        raise RuntimeError(msg("desktop_failed"))


@contextmanager
def running_desktop(root, *, port=None, reopen=True):
    """Keep the profile locked until both the last worker round and WebUI have ended."""
    root = root.absolute()
    secrets = root / "secrets"
    for folder in (root, secrets, root / "state"):
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.is_symlink() or (hasattr(folder, "is_junction") and folder.is_junction()):
            raise AgentError("unsafe_path", msg("desktop_config"))

    import uvicorn
    from .web.server import create_app

    with ExitStack() as resources:
        previous = os.environ.get("MEDIAAGENT_SECRET_DIR")
        os.environ["MEDIAAGENT_SECRET_DIR"] = str(secrets)
        if previous is None:
            resources.callback(os.environ.pop, "MEDIAAGENT_SECRET_DIR", None)
        else:
            resources.callback(os.environ.__setitem__, "MEDIAAGENT_SECRET_DIR", previous)
        service = Service.desktop(root / "config.toml")
        try:
            resources.enter_context(service.store.lock("desktop", timeout=0))
        except AgentError as exc:
            if exc.code != "busy":
                raise
            # The first process opens its own URL. No local client can supply a URL or code.
            if reopen:
                service.store.merge_memory(OPEN_REQUEST, lambda _: time.time_ns())
            yield None
            return

        settings = service.config.web
        if settings.get("tls_certificate") or settings["https_reverse_proxy"]:
            raise AgentError("configuration", msg("desktop_failed"))
        listener = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_STREAM))
        bound = bind_local(listener, settings["port"] if port is None else port)
        desktop = Desktop(service, bound)
        app = create_app(service, setup_code_callback=desktop.set_code)
        config = uvicorn.Config(app, host=HOST, port=bound, proxy_headers=False, access_log=False,
                                log_config=None, loop="asyncio", http="h11", ws="none", lifespan="on")
        server = uvicorn.Server(config)
        web = Thread(target=server.run, kwargs={"sockets": [listener]}, name="MediaAgent-WebUI")
        worker = Thread(target=desktop.run_worker, name="MediaAgent-Worker")
        web.start()
        try:
            deadline = time.monotonic() + 30
            while not server.started:
                if not web.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError(msg("desktop_failed"))
                time.sleep(0.02)
            worker.start()
            yield desktop
        finally:
            desktop.stop.set()
            server.should_exit = True
            web.join()
            if worker.is_alive():
                worker.join()
            desktop.set_code(None)


def icon_image():
    """Draw the WebUI's film/check icon at the resolution used for app bundles."""
    from PIL import Image, ImageDraw

    green = "#076752"
    image = Image.new("RGBA", (1024, 1024))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((0, 0, 1023, 1023), radius=240, fill=green)
    draw.rounded_rectangle((187, 280, 837, 744), radius=70, fill="#a6e6c7")
    for x in (252, 394, 556, 698):
        for y in (326, 647):
            draw.rounded_rectangle((x, y, x + 74, y + 51), radius=14, fill=green)
    draw.line(((382, 512), (475, 600), (647, 428)), width=78, fill=green, joint="curve")
    return image


def run_tray(desktop):
    import pystray

    def open_page():
        webbrowser.open(desktop.url)

    if sys.platform == "darwin":
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        from Foundation import NSObject
        from PyObjCTools.AppHelper import callAfter as dispatch

        # Finder sends a reopen event to the existing application on a second launch.
        class MediaAgentDelegate(NSObject):
            def applicationShouldHandleReopen_hasVisibleWindows_(self, application, visible):
                open_page()
                return False

        delegate = MediaAgentDelegate.alloc().init()
        application = NSApplication.sharedApplication()
        application.setActivationPolicy_(NSApplicationActivationPolicyAccessory)
        application.setDelegate_(delegate)
    else:
        def dispatch(callback, *args):
            callback(*args)

    def quit_app(icon):
        desktop.stop.set()
        icon.title = stopping
        icon.stop()

    def monitor(icon):
        state = None
        dispatch(setattr, icon, "visible", True)
        open_page()
        while not desktop.stop.wait(1):
            if desktop.reopen_requested():
                open_page()
            current = (bool(desktop.setup_code), desktop.worker_failed)
            if current != state:
                state = current
                dispatch(icon.update_menu)

    # Pystray evaluates this property on another thread. Keep the language, not the code.
    tray_language = language()

    def setup_label(_):
        with use_language(tray_language):
            return msg("desktop_setup", code=desktop.setup_code)

    stopping = msg("desktop_stopping")
    status = msg("desktop_running", url=desktop.url)
    item = pystray.MenuItem
    menu = pystray.Menu(
        item(msg("desktop_open"), open_page, default=True),
        item(status, None, enabled=False),
        item(setup_label, None, visible=lambda _: bool(desktop.setup_code), enabled=False),
        item(msg("desktop_worker_failed"), None, visible=lambda _: desktop.worker_failed, enabled=False),
        pystray.Menu.SEPARATOR,
        item(msg("desktop_quit"), quit_app),
    )
    icon = pystray.Icon("MediaAgent", icon_image().resize((64, 64)), "MediaAgent", menu)
    icon.run(setup=monitor)


def startup_error(message):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, message, "MediaAgent", 0x10)
    elif sys.platform == "darwin":
        from AppKit import NSAlert
        alert = NSAlert.alloc().init()
        alert.setMessageText_("MediaAgent")
        alert.setInformativeText_(message)
        alert.runModal()
    elif sys.stderr:
        print(message, file=sys.stderr)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="mediaagent-desktop")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--smoke", action="store_true")
    options = parser.parse_args(argv)
    choose_language = cli_language if options.smoke else desktop_language
    with use_language(choose_language()), ExitStack() as stack:
        try:
            root = options.data_dir
            if root is None:
                root = Path(stack.enter_context(TemporaryDirectory())).resolve() if options.smoke else data_directory()
            desktop = stack.enter_context(running_desktop(root, reopen=not options.smoke))
            if desktop is None:
                if options.smoke:
                    raise RuntimeError(msg("desktop_duplicate"))
                return 0
            stack.enter_context(use_language(choose_language(desktop.service.config.ui_language)))
            if options.smoke:
                desktop.smoke_check()
                if sys.stdout:
                    print(msg("desktop_smoke_ok"))
            else:
                run_tray(desktop)
            return 0
        except Exception:
            # Windowed executables may have no stdout or stderr. Never render exception data.
            if not options.smoke:
                startup_error(msg("desktop_failed"))
            elif sys.stderr:
                print(msg("desktop_failed"), file=sys.stderr)
            return 1


if __name__ == "__main__":
    raise SystemExit(main())
