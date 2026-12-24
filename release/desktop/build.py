"""Build a native installer on Windows or macOS from a reviewed source release."""

import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DIST = ROOT / "dist"


def freeze(work, icon):
    # Uvicorn and pystray load their selected backends by name.
    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", "MediaAgent", "--icon", icon, "--paths", ROOT / "src", "--copy-metadata", "mediaagent",
        "--copy-metadata", "pystray", "--copy-metadata", "Pillow",
        "--distpath", work, "--specpath", work, "--workpath", work / "build",
        "--add-data", f"{ROOT / 'src/mediaagent/interfaces/web/static'}:mediaagent/interfaces/web/static",
        "--add-data", f"{ROOT / 'src/mediaagent/integrations/plugins'}:mediaagent/integrations/plugins",
        "--add-data", f"{ROOT / 'LICENSE'}:.", "--add-data", f"{ROOT / 'NOTICE'}:.",
        "--hidden-import", "uvicorn.loops.asyncio", "--hidden-import", "uvicorn.protocols.http.h11_impl",
        "--hidden-import", "uvicorn.lifespan.on", "--hidden-import", "anyio._backends._asyncio",
        "--collect-data", "guessit", "--collect-data", "babelfish", "--collect-submodules", "babelfish.converters",
    ]
    if sys.platform == "darwin":
        command.extend(["--hidden-import", "pystray._darwin", "--osx-bundle-identifier", "org.mediaagent.desktop"])
    else:
        command.extend(["--hidden-import", "pystray._win32"])
    subprocess.run([*command, HERE / "launch.py"], cwd=ROOT, check=True)


def windows_setup(work, icon, version, arch):
    compiler = shutil.which("ISCC.exe")
    if compiler is None:
        compiler = Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe"
    name = f"MediaAgent-{version}-windows-{arch}-setup"
    architecture = "x64compatible" if arch == "x64" else "arm64"
    subprocess.run([
        compiler, f"/DCurrentVersion={version}", f"/DArchitecture={architecture}",
        f"/DBundleDir={work / 'MediaAgent'}", f"/DAppIcon={icon}",
        f"/DTargetDir={DIST}", f"/DInstallerName={name}", HERE / "setup.iss",
    ], check=True)
    return DIST / (name + ".exe")


def mac_dmg(work, version, arch):
    image = DIST / f"MediaAgent-{version}-macos-{arch}.dmg"
    folder = work / "disk"
    folder.mkdir()
    bundle = folder / "MediaAgent.app"
    (work / "MediaAgent.app").rename(bundle)
    # PyInstaller applies an ad-hoc signature unless a signing identity is supplied.
    subprocess.run(["codesign", "--verify", "--deep", "--strict", bundle], check=True)
    (folder / "Applications").symlink_to("/Applications", target_is_directory=True)
    subprocess.run(["hdiutil", "create", "-volname", "MediaAgent", "-srcfolder", folder,
                    "-ov", "-format", "UDZO", image], check=True)
    return image


def main():
    if sys.platform not in {"win32", "darwin"}:
        raise SystemExit("Run this build on the target Windows or macOS host.")
    arch = {"x86_64": "x64", "amd64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine().lower())
    if not arch:
        raise SystemExit(f"Unknown architecture: {platform.machine()}")
    from mediaagent.interfaces.desktop import icon_image

    version = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
    DIST.mkdir(exist_ok=True)
    with TemporaryDirectory() as temporary:
        work = Path(temporary).resolve()
        icon = work / ("app.ico" if sys.platform == "win32" else "app.icns")
        icon_image().save(icon)
        freeze(work, icon)
        if sys.platform == "win32":
            installer = windows_setup(work, icon, version, arch)
        else:
            installer = mac_dmg(work, version, arch)
        print(installer)


if __name__ == "__main__":
    main()
