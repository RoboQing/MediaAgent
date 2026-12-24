"""Exercise the actual installer in an isolated CI directory and keep the profile on upgrade."""

import hashlib
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from smoke import verify


def run(*args):
    subprocess.run([str(arg) for arg in args], check=True, timeout=240)


def check(root, install, uninstall):
    app = install()
    profile = verify(app, root, reinstall=install)
    settings = profile / "config.toml"
    previous = hashlib.sha256(settings.read_bytes()).digest()
    db = profile / "state" / "mediaagent.sqlite3"
    uninstall()
    if not db.is_file() or hashlib.sha256(settings.read_bytes()).digest() != previous or app.exists():
        raise RuntimeError("Unexpected application or profile state after uninstall")


def windows(root):
    package, = Path("dist").resolve().glob("MediaAgent-*-setup.exe")
    folder = root / "application"
    silent = ["/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/SP-"]

    def install():
        run(package, *silent, "/DIR=" + str(folder))
        return folder / "MediaAgent.exe"

    def uninstall():
        run(folder / "unins000.exe", *silent)
        for _ in range(100):
            if not folder.exists():
                break
            time.sleep(0.1)

    check(root, install, uninstall)


def macos(root):
    package, = Path("dist").resolve().glob("MediaAgent-*.dmg")
    mount = root / "volume"
    application = root / "MediaAgent.app"

    def install():
        run("ditto", mount / "MediaAgent.app", application)
        run("codesign", "--verify", "--deep", application)
        return application / "Contents" / "MacOS" / "MediaAgent"

    run("hdiutil", "attach", "-nobrowse", "-readonly", "-mountpoint", mount, package)
    try:
        check(root, install, lambda: shutil.rmtree(application))
    finally:
        run("hdiutil", "detach", mount)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as temp:
        {"win32": windows, "darwin": macos}[sys.platform](Path(temp).resolve())
