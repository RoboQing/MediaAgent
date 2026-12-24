"""Build, smoke-test and publish the four source-tagged Docker images for a release."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
import tomllib

PLATFORMS = ("linux/amd64", "linux/arm64")
DIGEST = r"sha256:[0-9a-f]{64}"
REVISION_LABEL = "org.opencontainers.image.revision"


def docker(*args, **kwargs):
    return subprocess.run(["docker", *args], check=True, text=True, **kwargs)


def pinned_compose(source, refs):
    compose = deepcopy(source)
    for service, spec in compose["services"].items():
        shared = "build" in spec and not service.startswith("harness-")
        spec.pop("build", None)
        spec["image"] = refs["mediaagent" if shared else service]
    compose["x-mediaagent"].pop("build")
    compose["x-mediaagent"]["image"] = refs["mediaagent"]
    return compose


def pin_external(image):
    digest = lookup_digest(image)
    if not digest:
        raise SystemExit(f"Missing NAS image {image}")
    ref = f"{image}@{digest}"
    raw = docker("buildx", "imagetools", "inspect", "--raw", ref, capture_output=True)
    platform_digests(json.loads(raw.stdout), image)
    return ref


def promote(image, targets, *, attempts=12, delay=5):
    for target, digest in targets.items():
        current = lookup_digest(target)
        if current is None:
            docker("buildx", "imagetools", "create", "--tag", target, f"{image}@{digest}")
            # GHCR can report a freshly pushed tag as unknown for a few seconds.
            for _ in range(attempts):
                current = lookup_digest(target)
                if current is not None:
                    break
                time.sleep(delay)
            else:
                raise SystemExit(f"Release tag {target} is still missing after promotion")
        if current != digest:
            raise SystemExit(f"Release tag {target} differs from the tested index {digest}")


def bundle(compose_yaml, tag, output=Path(".")):
    filename = output / f"MediaAgent-deploy-{tag}.tar.gz"
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp) / "MediaAgent"
        folder.mkdir()
        for name in (".env.example", "config.example.toml", "qbittorrent.default.conf",
                     "LICENSE", "NOTICE", "README.md", "README.en.md",
                     "docs/guides/nas-docker.md", "docs/guides/nas-docker.en.md",
                     "docs/images/guide/11-approved.png", "docs/images/guide-en/11-approved.png"):
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(name, target)
        shutil.copyfile("docs/agents/AGENTS.md", folder / "AGENTS.md")
        shutil.copyfile("docs/agents/AGENTS.en.md", folder / "AGENTS.en.md")
        (folder / "compose.yaml").write_text(compose_yaml)
        shutil.copyfile(folder / ".env.example", folder / ".env")
        subprocess.run(["docker", "compose", "--profile", "*", "config", "--quiet"], cwd=folder, check=True)
        (folder / ".env").unlink()
        with tarfile.open(filename, "w:gz") as archive:
            archive.add(folder, arcname="MediaAgent")
    filename.with_suffix(filename.suffix + ".sha256").write_text(
        hashlib.sha256(filename.read_bytes()).hexdigest() + "  " + filename.name + "\n")
    return filename


def bundle_plugins(output=Path(".")):
    """Attach each reviewed manifest byte-for-byte, independently of the host version."""
    source = Path(__file__).resolve().parents[1] / "src/mediaagent/integrations/plugins"
    for kind in ("catalog", "bonus"):
        raw = (source / f"{kind}.json").read_bytes()
        plugin = json.loads(raw)
        key, version = plugin["id"], plugin["version"]
        if key != f"mediaagent.{kind}" or not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version):
            raise SystemExit(f"Unexpected bundled plugin {kind}")
        file = output / f"MediaAgent-plugin-{key}-{version}.json"
        file.write_bytes(raw)
        file.with_suffix(".json.sha256").write_text(hashlib.sha256(raw).hexdigest() + "  " + file.name + "\n")


def check_version(tag, version):
    if tag != f"v{version}" or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit("Expected vMAJOR.MINOR.PATCH matching project.version")


def index_digest(summary):
    # Only the unindented Digest header describes the object addressed by the tag.
    match = re.search(rf"^Digest:[ \t]+({DIGEST})[ \t]*$", summary, re.M)
    if not match:
        raise SystemExit("Missing top-level digest in imagetools inspect output")
    return match.group(1)


def lookup_digest(ref, *, allow_new_package=False):
    result = subprocess.run(["docker", "buildx", "imagetools", "inspect", ref],
                            text=True, capture_output=True)
    if result.returncode == 0:
        return index_digest(result.stdout)
    error = result.stderr.lower()
    if re.search(r"denied|unauthorized|forbidden", error):
        # GHCR can deny reads before the first candidate push creates the package.
        if allow_new_package:
            return None
    elif "manifest unknown" in error or "name unknown" in error or f"{ref}: not found" in error:
        return None
    raise SystemExit(f"Cannot check {ref}: {result.stderr.strip()}")


def platform_digests(manifest, target):
    children = {}
    if "manifests" not in manifest:
        raise SystemExit(f"{target} is a single-platform image. Keep the tag intact and release a new version.")
    for child in manifest["manifests"]:
        platform = child.get("platform", {})
        name = f"{platform.get('os')}/{platform.get('architecture')}"
        kind = child.get("annotations", {}).get("vnd.docker.reference.type")
        if kind == "attestation-manifest" and name == "unknown/unknown":
            continue
        if name not in PLATFORMS or name in children or not re.fullmatch(DIGEST, child.get("digest", "")):
            raise SystemExit(f"Unexpected or invalid platform manifest for {name} in {target}")
        children[name] = child["digest"]
    if children.keys() != set(PLATFORMS):
        raise SystemExit(f"{target} must include both {', '.join(PLATFORMS)}. Release a new version for an existing tag.")
    return children


def check_revision(labels, revision, target, platform):
    if (labels or {}).get(REVISION_LABEL) != revision:
        raise SystemExit(f"Refusing to publish {target}: revision label mismatch for {platform}")


def build_image(args, candidate, revision, repo, version):
    docker("buildx", "build", "--platform", ",".join(PLATFORMS), "--push", *args,
           "--label", f"{REVISION_LABEL}={revision}",
           "--label", f"org.opencontainers.image.source=https://github.com/{repo}",
           "--label", f"org.opencontainers.image.version={version}", "-t", candidate, ".")


def smoke_test(image, digest, target, revision, program):
    raw = docker("buildx", "imagetools", "inspect", "--raw", f"{image}@{digest}", capture_output=True)
    for platform, child in platform_digests(json.loads(raw.stdout), target).items():
        ref = f"{image}@{child}"
        docker("pull", "--platform", platform, ref)
        labels = docker("image", "inspect", "--format", "{{json .Config.Labels}}", ref, capture_output=True)
        check_revision(json.loads(labels.stdout), revision, target, platform)
        command = ["--entrypoint", program, ref, "--version"] if program else [ref, "--help"]
        docker("run", "--rm", "--network", "none", "--platform", platform, *command)


def main():
    import yaml

    tag = os.environ["GITHUB_REF_NAME"]
    revision = os.environ["GITHUB_SHA"]
    repo = os.environ["GITHUB_REPOSITORY"]
    version = tomllib.loads(Path("pyproject.toml").read_text())["project"]["version"]
    check_version(tag, version)
    bundle_plugins()
    image = "ghcr.io/" + repo.lower()
    compose = yaml.safe_load(Path("compose.yaml").read_text())
    refs = {name: pin_external(spec["image"]) for name, spec in compose["services"].items() if "build" not in spec}
    builds = {"mediaagent": (version, ["--target", "runtime"], None)}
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
        builds[name] = (f"{name}-{version}", args, programs[engine])
    targets = {}
    for name, (label, args, program) in builds.items():
        target = f"{image}:{label}"
        digest = lookup_digest(target, allow_new_package=name == "mediaagent")
        if digest is None:
            candidate = f"{image}:build-{name}-{revision}"
            build_image(args, candidate, revision, repo, version)
            # Retry after the candidate push with normal, fail-closed registry checks.
            digest = lookup_digest(target) or lookup_digest(candidate)
            if digest is None:
                raise SystemExit(f"Missing candidate {candidate} after push")
        smoke_test(image, digest, target, revision, program)
        refs[name] = f"{image}@{digest}"
        targets[target] = digest

    # All eight entry points have passed. Promote the exact tested indexes.
    promote(image, targets)
    bundle(yaml.safe_dump(pinned_compose(compose, refs), allow_unicode=True, sort_keys=False), tag)


if __name__ == "__main__":
    main()
