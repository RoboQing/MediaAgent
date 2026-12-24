"""Start the installed desktop twice and check a populated profile across restarts."""

import argparse
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from mediaagent.app.service import Service


def verify(executable, directory, *, reinstall=None):
    profile = directory / "Desktop profile"
    args = ["--smoke", "--data-dir", profile]
    subprocess.run([executable, *args], check=True, timeout=90)

    settings = profile / "config.toml"
    source = directory / "My movies"
    source.mkdir()
    for name in ("Example.mkv", "Example.en.srt", "Example.nfo", "poster.jpg"):
        (source / name).write_bytes(name.encode())
    adapters = Mock()
    adapters.metadata.return_value.get.return_value = {"images": {}}
    secrets = profile / "secrets"
    with patch.dict(os.environ, MEDIAAGENT_SECRET_DIR=str(secrets)):
        service = Service.from_file(settings, adapters)
        service.settings_update("ui.language", "en")
        service.settings_update("sources.desktop", str(source))
        service.add_service("tmdb", "default", {"url": "https://127.0.0.1:9/3"}, {"token": "desktop-smoke"})
        reference = service.config.data["tmdb"]["token_file"]
        job = service.submit_goal("Desktop smoke", [{"root": "desktop", "path": "Example.mkv"}], execution="dry_run")
        service.cancel_task(job["id"])
        history = service.settings_history()
        task = service.store.job(job["id"])
        before = {path: path.read_bytes() for path in (settings, secrets / reference, *source.iterdir())}

        if reinstall is not None:
            executable = reinstall()
        subprocess.run([executable, *args], check=True, timeout=90)
        restarted = Service.from_file(settings, adapters)
        if restarted.settings_history() != history or restarted.store.job(job["id"]) != task:
            raise RuntimeError("Desktop restart changed settings history or the saved task.")
        for path, expected in before.items():
            if path.read_bytes() != expected:
                raise RuntimeError(f"Desktop restart changed a saved {path.suffix or 'credential'} file.")
    return profile


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("executable", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory() as temporary:
        verify(args.executable.resolve(strict=True), Path(temporary).resolve())
    print("Desktop startup, restart and saved profile checks passed.")


if __name__ == "__main__":
    main()
