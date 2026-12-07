import hashlib
from .capabilities import REFS, SUBTITLE_MAPPINGS, capability
from .config import AgentError
from .files import VIDEO, fingerprint, relative
from . import subtitles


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
            raise AgentError("invalid_arguments", "Supply between one and 12 languages")
        root = self.files.root("library")
        return subtitles.inventory(root, self.subtitle_directory(root, directory),
                                   [subtitles.language(value) for value in languages], limit, offset)

    @capability('read', audiences=('mcp', 'chat'))
    def probe_subtitle_tracks(self, video: str):
        library = self.files.root("library")
        path = self.files.path(library, video)
        actual = path.resolve(strict=True)
        if path.suffix.lower() not in VIDEO or not actual.is_file():
            raise AgentError("invalid_media", "Expected an existing library video")
        if not actual.is_relative_to(library) and not any(actual.is_relative_to(root) for root in self.config.roots.values()):
            raise AgentError("unsafe_path", "Video resolves outside authorized storage")
        return {"video": video, "embedded": subtitles.embedded_tracks(actual)}

    @capability('read', audiences=('mcp', 'chat', 'goal'))
    def discover_subtitles(self, source: str, directory: str = "", limit: int = 50, offset: int = 0):
        self.bounds(limit, offset, 100)
        if source not in self.config.roots:
            raise AgentError("not_found", "Unknown subtitle source")
        root = self.files.root(source)
        return [{"root": source, "path": item} for item in subtitles.discover(
            root, self.subtitle_directory(root, directory), limit, offset)]

    @capability('read', audiences=('mcp', 'chat', 'goal'), files=REFS)
    def inspect_subtitle_inputs(self, files: list[dict], limit: int = 80, offset: int = 0):
        self.bounds(limit, offset, 100)
        if not isinstance(files, list) or not 1 <= len(files) <= 20:
            raise AgentError("invalid_arguments", "Supply one to 20 subtitle inputs")
        from itertools import islice

        def entries():
            for index, ref in enumerate(files):
                path, _ = subtitles.input_file(self, ref)
                for member in subtitles.list_inputs(path):
                    yield {"input": index, "file": path.name, **member}

        return list(islice(entries(), offset, offset + limit))

    def _subtitle_entries(self, files, mappings):
        if (not isinstance(files, list) or not 1 <= len(files) <= 20 or not isinstance(mappings, list)
                or not 1 <= len(mappings) <= 300):
            raise AgentError("invalid_arguments", "Supply subtitle inputs and one to 300 mappings")
        library = self.files.root("library")
        listings = {}
        targets = set()
        total = 0
        for mapping in mappings:
            if not isinstance(mapping, dict) or set(mapping) != {"input", "member", "video", "language"}:
                raise AgentError("invalid_arguments", "Expected input, member, video and language per subtitle")
            index = mapping["input"]
            if type(index) is not int or not 0 <= index < len(files):
                raise AgentError("invalid_arguments", "Unknown subtitle input index")
            if index not in listings:
                path, signature = subtitles.input_file(self, files[index])
                listings[index] = (path, signature, subtitles.list_inputs(path))
            path, signature, listing = listings[index]
            ext, content = subtitles.read_member(path, mapping["member"], listing)
            if fingerprint(path.stat()) != signature:
                raise AgentError("source_changed", "Subtitle input changed")
            total += len(content)
            if total > 32 * 1024 * 1024:
                raise AgentError("invalid_subtitle", "Subtitle batch exceeds 32 MiB")
            lang = subtitles.language(mapping["language"])
            video = self.files.path(library, mapping["video"])
            if not video.is_file() or video.suffix.lower() not in VIDEO:
                raise AgentError("invalid_media", "Subtitle target must be an existing library video")
            target = video.with_suffix(f".{lang}{ext}").relative_to(library).as_posix()
            if target.casefold() in targets:
                raise AgentError("target_conflict", f"Duplicate subtitle target: {target}")
            targets.add(target.casefold())
            metadata = {"target": target, "source_fingerprint": signature, "video_fingerprint": fingerprint(video.stat()),
                        "sha256": hashlib.sha256(content).hexdigest(), "extension": ext}
            yield {**mapping, **metadata}, content

    @capability('propose', audiences=('mcp', 'chat'), files=REFS, mappings=SUBTITLE_MAPPINGS)
    def propose_subtitles(self, files: list[dict], mappings: list[dict]):
        items = [metadata for metadata, _ in self._subtitle_entries(files, mappings)]
        return self.store.save_plan("subtitles", {"items": items, "files": files, "policy": self.config.policy_version})

    @capability('mutate')
    def apply_subtitle_plan(self, plan_id: str):
        self.config.require("copy_subtitles")
        plan = self.store.plan(plan_id)
        if plan["kind"] != "subtitles" or plan["policy"] != self.config.policy_version:
            raise AgentError("invalid_state", "Expected a subtitle plan for the current configuration")
        fields = {"input", "member", "video", "language"}
        mappings = [{key: item[key] for key in fields} for item in plan["items"]]
        entries = []
        for expected, (metadata, content) in zip(plan["items"], self._subtitle_entries(plan["files"], mappings), strict=True):
            if expected != metadata:
                raise AgentError("source_changed", "Subtitle inputs or target video changed since review")
            entries.append({**metadata, "content": content})
        result = self.copy_subtitles(entries)
        self.store.mark(plan_id, "applied")
        return result
