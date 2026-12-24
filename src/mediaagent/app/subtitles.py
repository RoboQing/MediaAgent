"""Subtitle discovery, inspection of staged inputs, subtitle plans and copies next to library videos.

stage() is the compatibility adapter for attach-subtitle.
Relies on Service attributes: config, store, files and executor, plus bounds() from ConfigurationService.
"""

import hashlib
import os

from ..i18n import msg
from ..capabilities import REFS, SUBTITLE_MAPPINGS, capability
from ..config import AgentError
from ..config.file_service import CALL_AUDIENCE
from ..library import subtitles
from ..paths.validation import relative
from ..domain import VIDEO, MediaRef, SubtitleCopyBody, SubtitleCopyItem
from ..library.files import fingerprint
from ..library.subtitles import INPUTS
from .uploads import stage_upload, upload_path


def check_input_ref(ref):
    if not isinstance(ref, dict) or set(ref) != {"root", "path"} or not isinstance(ref["root"], str):
        raise AgentError("invalid_arguments", msg("app_subtitle_ref"))
    if not isinstance(ref["path"], str):
        raise AgentError("invalid_path", msg("app_subtitle_path"))


def input_file(service, ref):
    """Resolve a staged upload or an authorized source reference to a subtitle input path and its fingerprint."""
    if ref["root"] == "uploads":
        path = upload_path(service, ref)
    else:
        ref = service.refs([ref])[0]
        path = service.files.file(service.files.root(ref["root"]), ref["path"])
    return path, fingerprint(path.stat())


def stage(service, name, stream):
    """Retain the original subtitle filename rules for the deprecated CLI command."""
    filename = relative(name)
    if len(filename.parts) != 1 or filename.suffix.lower() not in INPUTS:
        raise AgentError("invalid_subtitle", msg("app_subtitle_filename"))
    # Preserve attach-subtitle's rejection of empty inputs before publishing a ref.
    first = stream.read(1)
    if not first:
        raise AgentError("invalid_subtitle", msg("app_subtitle_empty"))

    def chunks():
        yield first
        yield from iter(lambda: stream.read(64 * 1024), b"")

    return stage_upload(service, name, chunks())


class SubtitleService:
    """Inspect and plan subtitle attachments through the common executor."""

    def copy_subtitles(self, entries):
        return self.executor.copy_subtitles(entries)

    def subtitle_directory(self, root, directory):
        return self.files.path(root, relative(directory, portable=self.files.portable(root)).as_posix() + "/probe").parent if directory else root

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def subtitle_inventory(self, directory: str = "", languages: list[str] | None = None,
                           limit: int = 50, offset: int = 0):
        self.bounds(limit, offset, 100)
        if languages is None:
            languages = ["zh-CN", "zh-TW"]
        if not isinstance(languages, list) or not 1 <= len(languages) <= 12:
            raise AgentError("invalid_arguments", msg("app_subtitle_languages"))
        root = self.files.root("library")
        return subtitles.inventory(root, self.subtitle_directory(root, directory),
                                   [subtitles.language(value) for value in languages], limit, offset)

    def _subtitle_video(self, video):
        library = self.files.root("library")
        path = self.files.path(library, video)
        actual = path.resolve(strict=True)
        if path.suffix.lower() not in VIDEO or not actual.is_file():
            raise AgentError("invalid_media", msg("app_existing_video"))
        if not actual.is_relative_to(library) and not any(actual.is_relative_to(root) for root in self.config.roots.values()):
            raise AgentError("unsafe_path", msg("app_video_outside_storage"))
        return actual

    @capability('read', audiences=('mcp', 'chat'))
    def probe_subtitle_tracks(self, video: str):
        return {"video": video, "embedded": subtitles.embedded_tracks(self._subtitle_video(video))}

    @capability('read', audiences=('mcp', 'chat', 'goal'),
                description="Find subtitle candidates. Set video to a path relative to the media library to "
                            "limit matches to that video, or omit it to browse the directory.")
    def discover_subtitles(self, source: str, directory: str = "", limit: int = 50, offset: int = 0, video: str = ""):
        self.bounds(limit, offset, 100)
        if source not in self.config.roots:
            raise AgentError("not_found", msg("app_subtitle_root"))
        root = self.files.root(source)
        matches = None
        if video:
            self._subtitle_video(video)
            record = next((row for row, _, _ in self._organized_videos(video)), None)
            matches = subtitles.for_video(video, source, record)
        return [{"root": source, "path": item} for item in subtitles.discover(
            root, self.subtitle_directory(root, directory), limit, offset, matches=matches)]

    @capability('read', audiences=('mcp', 'chat', 'goal'), files=REFS)
    def inspect_subtitle_inputs(self, files: list[dict], limit: int = 80, offset: int = 0):
        self.bounds(limit, offset, 100)
        if not isinstance(files, list) or not 1 <= len(files) <= 20:
            raise AgentError("invalid_arguments", msg("app_subtitle_inputs"))
        from itertools import islice

        def entries():
            for index, ref in enumerate(files):
                check_input_ref(ref)
                path, _ = input_file(self, ref)
                for member in subtitles.list_inputs(path):
                    yield {"input": index, "file": path.name, **member}

        return list(islice(entries(), offset, offset + limit))

    def _subtitle_entries(self, files, mappings):
        if (not isinstance(files, list) or not 1 <= len(files) <= 20 or not isinstance(mappings, list)
                or not 1 <= len(mappings) <= 300):
            raise AgentError("invalid_arguments", msg("app_subtitle_mappings"))
        for ref in files:
            check_input_ref(ref)
        library = self.files.root("library")
        listings = {}
        targets = set()
        total = 0
        for mapping in mappings:
            if not isinstance(mapping, dict) or set(mapping) != {"input", "member", "video", "language"}:
                raise AgentError("invalid_arguments", msg("app_subtitle_entry"))
            index = mapping["input"]
            if type(index) is not int or not 0 <= index < len(files):
                raise AgentError("invalid_arguments", msg("app_subtitle_index"))
            if index not in listings:
                path, signature = input_file(self, files[index])
                listings[index] = (path, signature, subtitles.list_inputs(path))
            path, signature, listing = listings[index]
            ext, content = subtitles.read_member(path, mapping["member"], listing)
            if fingerprint(path.stat()) != signature:
                raise AgentError("source_changed", msg("app_subtitle_changed"))
            total += len(content)
            if total > 32 * 1024 * 1024:
                raise AgentError("invalid_subtitle", msg("app_subtitle_size"))
            lang = subtitles.language(mapping["language"])
            video = self.files.path(library, mapping["video"])
            if not video.is_file() or video.suffix.lower() not in VIDEO:
                raise AgentError("invalid_media", msg("app_subtitle_target"))
            target = video.with_suffix(f".{lang}{ext}").relative_to(library).as_posix()
            if target.casefold() in targets:
                raise AgentError("target_conflict", msg("app_duplicate_subtitle", target=target))
            targets.add(target.casefold())
            yield SubtitleCopyItem(**mapping, target=target, source_fingerprint=signature,
                                   video_fingerprint=fingerprint(video.stat()),
                                   sha256=hashlib.sha256(content).hexdigest(), extension=ext), content

    @capability('propose', audiences=('mcp', 'chat'), files=REFS, mappings=SUBTITLE_MAPPINGS)
    def propose_subtitles(self, files: list[dict], mappings: list[dict]):
        return self._propose_subtitles(files, mappings)

    def _propose_subtitles(self, files, mappings, goal_id=None):
        items = tuple(item for item, _ in self._subtitle_entries(files, mappings))
        body = SubtitleCopyBody(self.config.policy_version, tuple(map(MediaRef.from_record, files)), items, goal_id)
        library = self.files.root("library")
        missing = any(not os.path.lexists(self.files.path(library, item.target)) for item in items)
        return self.store.save_plan("subtitles", body.record(), renew_applied=missing)

    @capability("read")
    def preview_subtitle_plan(self, plan_id: str):
        """Review current subtitle destinations before approving a write."""
        plan = self.store.plan(plan_id)
        if plan["kind"] != "subtitles":
            raise AgentError("invalid_state", msg("app_subtitle_plan"))
        return {**plan, **self.executor.subtitle_preview(plan), "proposals": self.store.subtitle_proposals(plan_id)}

    @capability('mutate')
    def apply_subtitle_plan(self, plan_id: str, expected_digest: str | None = None):
        with self.store.lock("goal-proposal"):
            plan = self.store.plan(plan_id)
            if plan.get("goal_id") or self.store.subtitle_proposals(plan_id):
                raise AgentError("permission_denied", msg("app_goal_subtitles"))
            return self._apply_subtitle_plan(plan, expected_digest)

    def _apply_subtitle_plan(self, plan, expected_digest, *, dry_run=False):
        if plan["kind"] != "subtitles" or plan["policy"] != self.config.policy_version:
            raise AgentError("invalid_state", msg("app_subtitle_config"))
        if CALL_AUDIENCE.get() == "web" and expected_digest is None:
            raise AgentError("target_changed", msg("app_review_subtitles"))
        if dry_run:
            with self.store.lock():
                self.executor.check_subtitle_preview(plan, expected_digest)
            return
        self.config.require("copy_subtitles")
        fields = {"input", "member", "video", "language"}
        mappings = [{key: item[key] for key in fields} for item in plan["items"]]
        entries = []
        for expected, (metadata, content) in zip(plan["items"], self._subtitle_entries(plan["files"], mappings), strict=True):
            actual = metadata.record()
            if expected != actual:
                raise AgentError("source_changed", msg("app_stale_subtitles"))
            entries.append({**actual, "content": content})
        return self.executor.copy_subtitles(entries, plan=plan, expected_digest=expected_digest)
