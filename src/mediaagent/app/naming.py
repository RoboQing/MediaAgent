"""Read-only filename previews using the same checked destinations as planning."""

from pathlib import Path

from ..capabilities import capability
from ..config.preferences import DEFAULT_TEMPLATES, NAMING_FIELDS, validate_template
from ..domain import VIDEO, LinkPlan, MediaIdentity, OrganizationBody
from ..errors import AgentError
from ..i18n import msg
from ..library.duplicates import existing_work_dirs
from ..recognition.naming import filename_values, source_values
from ..recognition.recognition import make_items, subtitle_pairs, subtitle_target, target_for


SAMPLES = {
    "movie": ("Sea.of.Stars.2024.mkv", MediaIdentity("movie", 12345, "Sea of Stars", 2024, edition="Extended"), "1920x1080"),
    "tv": ("North.Shore.S01E02-E03.mkv", MediaIdentity("tv", 67890, "North Shore", 2023, 1, (2, 3)), "3840x2160"),
}


class NamingService:
    @capability("read", kind={"enum": ["movie", "tv"]}, index={"minimum": 0})
    def preview_naming(self, kind: str, template: str | None = None, job_id: str | None = None, index: int = 0):
        """Preview a movie or TV filename and its matching subtitles without changing the job."""
        if kind not in ("movie", "tv") or type(index) is not int or index < 0 or (job_id is None and index):
            raise AgentError("invalid_arguments", msg("naming_sample"))
        template = self.config.naming[kind] if template is None else validate_template(kind, template)
        if job_id is None:
            name, work, quality = SAMPLES[kind]
            values = filename_values(work, quality)
            default = self.config.layout["defaults"][kind]
            folder = next(row["folder"] for row in self.config.layout["libraries"] if row["name"] == default)
            target = target_for(Path(name), work, folder=folder, template=template, values=values)
            subtitles = [subtitle_target(target, suffix, kind) for suffix in (".zh.srt", ".en.ass")]
            result = {"source": name, "values": values, "target": target, "subtitles": subtitles, "conflicts": []}
        else:
            try:
                result = self._job_naming(kind, template, job_id, index)
            except OSError:
                raise AgentError("storage_unavailable", msg("naming_sample")) from None
        quality = result["values"]["quality"]
        if quality == "unknown":
            result["warning"] = msg("naming_quality")
        return {**result, "kind": kind, "template": template, "default": DEFAULT_TEMPLATES[kind],
                "fields": list(NAMING_FIELDS[kind]), "revision": self.config.fingerprint[2],
                "quality_status": "not_requested" if not quality else "unknown" if quality == "unknown" else "known"}

    def _job_naming(self, kind, template, job_id, index):
        if not self.store or not isinstance(job_id, str) or not job_id:
            raise AgentError("invalid_arguments", msg("naming_sample"))
        job = self.store.job(job_id)
        records = self.store.records(job_id)
        if index >= len(records):
            raise AgentError("invalid_arguments", msg("naming_sample"))
        row = records[index]
        ref, work = row.source, row.identity
        if (not work or work.kind != kind or ref.root not in self.config.roots or ref.source_changed
                or not ref.fingerprint or Path(ref.path).suffix.lower() not in VIDEO):
            raise AgentError("invalid_mapping", msg("naming_sample"))
        refs = [record.source.record() for record in records]
        if self._refresh_plan_sources([refs[index]]):
            raise AgentError("source_changed", msg("provider_changed_video", path=ref.path))
        listing = {}
        existing, _ = existing_work_dirs(self.files.root("library"), self.store, [work.record()],
                                          self.config.storage_version, listing)
        choices = {}
        if self.config.categories:
            choices[index] = self._classification(work, ref.root, self.tmdb(required=False),
                                                  preferred=row.preferred_library,
                                                  existing=existing.get((kind, work.tmdb_id)))
        values = source_values(self.files, ref, work, template)
        pairs = subtitle_pairs(records, (job["body"].get("download") or {}).get("files", []))
        items = make_items(self.files, refs, {index: work}, self.config.link_mode, self.config.destinations,
                           existing, self.config.layout["libraries"], records, pairs,
                           naming={kind: template}, classifications=choices, values={index: values})
        body = OrganizationBody(self.config.policy_version, self.config.storage_version)
        plan = LinkPlan("", "organization", "ready", body, tuple(items), {})
        try:
            report = self.executor.validate(plan, preview=True, listing=listing)
        except AgentError as exc:
            if exc.code not in {"target_conflict", "duplicate_media"}:
                raise
            conflicts = [str(exc)]
        else:
            conflicts = [msg("naming_taken", target=target) if paths == [target]
                         else msg("fs_conflict", target=target, conflicts=", ".join(paths))
                         for target, paths in report["conflicts"].items()]
            if report.get("mount_warning"):
                conflicts.append(report["mount_warning"]["message"])
        return {"source": Path(ref.path).name, "target": items[0].target, "values": values,
                "subtitles": [item.target for item in items[1:]], "conflicts": conflicts}
