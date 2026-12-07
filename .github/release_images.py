"""Build, smoke-test and publish the four source-tagged Docker images for a release."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import tomllib

import yaml


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, text=True, **kwargs)


def bundle(compose, refs, tag):
    for service, spec in compose["services"].items():
        spec.pop("build")
        spec["image"] = refs[service] if service.startswith("harness-") else refs["mediaagent"]
    compose["x-mediaagent"].pop("build")
    compose["x-mediaagent"]["image"] = refs["mediaagent"]
    filename = Path(f"MediaAgent-deploy-{tag}.tar.gz")
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "MediaAgent"
        folder.mkdir()
        for name in (".env.example", "config.example.toml", "LICENSE", "NOTICE", "README.md"):
            shutil.copyfile(name, folder / name)
        (folder / "compose.yaml").write_text(yaml.safe_dump(compose, allow_unicode=True, sort_keys=False))
        shutil.copyfile(folder / ".env.example", folder / ".env")
        subprocess.run(["docker", "compose", "--profile", "*", "config", "--quiet"], cwd=folder, check=True)
        (folder / ".env").unlink()
        with tarfile.open(filename, "w:gz") as archive:
            archive.add(folder, arcname="MediaAgent")
    filename.with_suffix(filename.suffix + ".sha256").write_text(
        hashlib.sha256(filename.read_bytes()).hexdigest() + "  " + filename.name + "\n")


def build_image(args, target, revision, repo, version):
    docker("build", *args, "--label", f"org.opencontainers.image.revision={revision}",
           "--label", f"org.opencontainers.image.source=https://github.com/{repo}",
           "--label", f"org.opencontainers.image.version={version}", "-t", target, ".")


def main():
    tag = os.environ["GITHUB_REF_NAME"]
    revision = os.environ["GITHUB_SHA"]
    repo = os.environ["GITHUB_REPOSITORY"]
    version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    if tag != f"v{version}" or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("Expected vMAJOR.MINOR.PATCH matching project.version")
    image = "ghcr.io/" + repo.lower()
    compose = yaml.safe_load(Path("compose.yaml").read_text())
    builds = {"mediaagent": (version, ["--target", "runtime"], ["--help"])}
    programs = {"codex": "codex", "claude_code": "claude", "deepseek_harness": "dsh"}
    for name, spec in compose["services"].items():
        if not name.startswith("harness-"):
            continue
        settings = spec["build"]
        engine = settings["args"]["ENGINE"]
        # Build with the pinned default from Compose independently of the runner environment.
        pinned = re.fullmatch(r"\$\{[A-Z_]+:-([^}]+)\}", settings["args"]["HARNESS_VERSION"]).group(1)
        args = ["-f", settings["dockerfile"], "--build-arg", "ENGINE=" + engine,
                "--build-arg", "HARNESS_VERSION=" + pinned]
        builds[name] = (f"{name}-{version}", args, ["--entrypoint", programs[engine]])
    refs = {}
    pending = {}
    for name, (label, args, check) in builds.items():
        target = f"{image}:{label}"
        pull = subprocess.run(["docker", "pull", target], text=True, capture_output=True)
        # GHCR can deny a pull before a new package exists. Establish the package
        # under a commit-specific tag and check the version again before publishing.
        built = False
        if name == "mediaagent" and pull.returncode and re.search(r"denied|unauthorized", pull.stderr, re.I):
            candidate = f"{image}:build-{revision}"
            build_image(args, candidate, revision, repo, version)
            docker("run", "--rm", "--network", "none", candidate, "--help")
            docker("push", candidate)
            docker("tag", candidate, target)
            built = True
            pull = subprocess.run(["docker", "pull", target], text=True, capture_output=True)
        if pull.returncode == 0:
            labels = json.loads(docker("image", "inspect", target, "--format", "{{json .Config.Labels}}",
                                      capture_output=True).stdout) or {}
            if labels.get("org.opencontainers.image.revision") != revision:
                raise SystemExit(f"Refusing to overwrite existing tag {target}")
        elif re.search(r"manifest unknown|name unknown|not found", pull.stderr, re.I):
            if not built:
                build_image(args, target, revision, repo, version)
            pending[name] = target
        else:
            raise SystemExit(f"Cannot check {target}: {pull.stderr}")
        if name == "mediaagent":
            docker("run", "--rm", "--network", "none", target, *check)
        else:
            docker("run", "--rm", "--network", "none", *check, target, "--version")
    for target in pending.values():
        docker("push", target)
    for name, (label, _, _) in builds.items():
        digests = json.loads(docker("image", "inspect", f"{image}:{label}", "--format",
                                    "{{json .RepoDigests}}", capture_output=True).stdout)
        refs[name] = next(ref for ref in digests if ref.startswith(image + "@sha256:"))
    bundle(compose, refs, tag)


if __name__ == "__main__":
    main()
