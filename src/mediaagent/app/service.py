"""The Service facade, the capability REGISTRY and invoke, the single entry point for every interface.

Service combines the application services by multiple inheritance and owns the shared attributes they rely
on: config, integrations, store, goals, settings_file, files, executor and router.
"""

from contextlib import ExitStack, contextmanager
from contextvars import ContextVar

from ..i18n import msg
from ..capabilities import Registry
from ..config import Config
from ..config.file_service import CALL_AUDIENCE, INVALID, SettingsFile, configuration_error, confirm_plan_impact, file_error
from ..errors import AgentError
from ..library.execution import Executor
from ..library.files import Files
from ..intelligence import Router
from ..integrations import BuiltinIntegrations, Integrations
from ..store.store import AUDIT_INTERFACE, Store
from ..store.goal_store import GoalStore
from .chat import ChatSessions, ChatWorkers
from .goals import GoalService
from .health import SCHEDULE, HealthService
from .configuration import ConfigurationService
from .placement import PlacementService
from .plugins import PluginService
from .categories import CategoryService
from .corrections import CorrectionService
from .naming import NamingService
from .service_discovery import ServiceDiscovery
from .settings import SettingsCapabilities
from .inspection import InspectionService
from .media_queries import MediaQueryService
from .plex_paths import PlexPathService
from .qbit_mappings import QbitMappingService
from .downloads import DownloadService
from .planning import PlanningService
from .library import LibraryService
from .overview import OverviewService
from .subtitles import SubtitleService
from .tasks import TaskService
from .uploads import UploadService
from .worker import WorkerService


# Calling interface recorded in the audit table, by registry audience.
INTERFACES = {"operator": "cli", "desktop": "desktop", "mcp": "mcp", "web": "web", "chat": "chat", "planner": "planner", "goal": "goal"}
# Internal scheduling capabilities run every serve round. A successful call gets no row of its own, so idle
# workers do not grow the audit table; the state changes they make are audited where they happen.
SCHEDULING = frozenset({"tick", "run_worker_once", "dispatch_harness_goal"})


def configured_language(filename):
    """Select startup messages before service initialization, even for an incomplete configuration."""
    try:
        config = Config(filename, load=False)
        if config.filename.is_file():
            ui = config.read_base().get("ui")
            if isinstance(ui, dict) and ui.get("language") in ("en", "zh"):
                return ui["language"]
    except INVALID:
        pass  # The normal configuration loader reports the actual error.
    return "auto"


class CallConfig:
    """Resolve configuration for components shared across concurrent capability calls."""
    def __init__(self, settings_file):
        self.settings_file = settings_file
        self.bound = ContextVar("call_config", default=None)

    def current(self):
        return self.bound.get() or self.settings_file.config

    def __getattr__(self, name):
        return getattr(self.current(), name)


# Inspect the file without migrating or creating a state database on a fresh CLI invocation.
FILE_INSPECTIONS = {"detect_plex_paths", "preview_ignore_rules", "preview_category", "preview_naming"}


class Service(ServiceDiscovery, ChatSessions, SettingsCapabilities, ConfigurationService, InspectionService,
              PlexPathService, QbitMappingService, MediaQueryService, DownloadService, PlanningService,
              CategoryService, CorrectionService, NamingService, PluginService,
              LibraryService, PlacementService, SubtitleService, UploadService, TaskService, WorkerService, GoalService,
              OverviewService, HealthService):
    """Shared application entry point for the CLI, MCP, and internal workflows."""

    def __init__(self, config, integrations: Integrations | None = None, *, inspection_only=False, health_only=False):
        self.integrations = integrations if integrations is not None else BuiltinIntegrations()
        self.store = None
        self.settings_file = SettingsFile(self, config)
        self.call_config = CallConfig(self.settings_file)
        self.files = Files(self.call_config)
        if inspection_only:
            return
        if health_only:
            self.settings_file.inspection_config()
        self.store = self.settings_file.store = Store(config.state, source_locator=self._source_locator)
        # A full pass by a peer since this service started also covers our first round.
        self._initial_health = (self.store.recall(SCHEDULE) or {}).get("last_full")
        self._worker_started = False
        self.goals = GoalStore(self.store)
        self.chat_workers = ChatWorkers()
        self.reload_setup()
        if health_only:
            return
        if self.settings_file.error and self.settings_file.fingerprint is None:
            raise configuration_error(self.settings_file.error)
        self.executor = Executor(self.call_config, self.store, self.files, check_move=self._check_move)
        self.router = Router(self.call_config, lambda name, arguments: self.invoke(name, arguments, "planner"),
                             REGISTRY.schemas("planner"), record=self.store.record_model_usage)

    def _source_locator(self):
        """Use one set of declared storage views for the entire lookup, without accessing disk."""
        roots = self.config.roots
        space = self._path_inspection()

        def locate(root, path, *, aliases=False):
            location = space.source_location(roots[root], path) if space.mounts and root in roots else None
            if not aliases:
                return location or (root, path)
            views = {(root, path)}
            if location:
                for local in space.source_views(location):
                    for name, base in roots.items():
                        if local != base and local.is_relative_to(base):
                            relative = local.relative_to(base).as_posix()
                            if space.source_location(base, relative) == location:
                                views.add((name, relative))
            return views

        return locate

    @property
    def config(self):
        return self.call_config.current()

    @classmethod
    def desktop(cls, path):
        """Apply desktop defaults once. Existing user profiles keep all their settings."""
        created = SettingsFile.create_desktop_file(path)
        service = cls.from_file(path)
        # The tray serves a loopback HTTP listener, including on the next start.
        service.settings_file.runtime_locked = {("web", "https_reverse_proxy")}
        service.settings_file.desktop_defaults(created)
        return service

    @classmethod
    def from_file(cls, path, integrations: Integrations | None = None, *, inspect=None):
        """Load the configuration file at path and build the service, so interfaces need not import config."""
        if inspect == "settings_check":
            return cls(Config(path, load=False), integrations, inspection_only=True)
        try:
            return cls(Config(path), integrations, inspection_only=inspect in FILE_INSPECTIONS,
                       health_only=inspect == "health_report")
        except INVALID as exc:
            if inspect not in {"settings_show", "health_report"}:
                if isinstance(exc, AgentError):
                    raise
                detail = file_error(path, exc)
                raise AgentError("configuration", f'{detail["location"]} {detail["message"]}') from None
            service = cls(Config(path, load=False), integrations, inspection_only=True)
            service.settings_file.error = file_error(service.config.filename, exc)
            return service

    @contextmanager
    def work_unit(self, lock=None):
        """Bind an independent unit after admission, releasing setup before running it."""
        with ExitStack() as work:
            if lock:
                with self.store.lock("setup"):
                    work.enter_context(self.store.lock(lock))
                    if self.settings_file.needs_refresh():
                        self.settings_file.refresh_locked()
            else:
                self.reload_setup()
            self.settings_file.require_current_mount()
            binding = self.call_config.bound.set(self.settings_file.config)
            work.callback(self.call_config.bound.reset, binding)
            yield

    @property
    def registry(self):
        return REGISTRY

    def invoke(self, name, arguments, audience="operator", interface=None, *, deferred=()):
        """Run a capability for an interface. Arguments are untrusted until the registry checks them.

        The interface (cli, mcp, web, chat, planner or goal) defaults from the audience and is recorded on
        every audit row the call writes. Each mutate call also gets its own audit row with the capability
        name and outcome, except successful internal scheduling calls; argument values are never recorded
        because they may carry private data. Successful propose calls record the created object's ID
        when the capability returns one.

        deferred names arguments whose shape the capability checks itself, so the operator CLI keeps the
        error messages it has reported since v0.1.0. Only the operator audience may defer.
        """
        interface = interface or INTERFACES.get(audience)
        if interface not in INTERFACES.values():
            raise AgentError("invalid_arguments", msg("app_caller"))
        if deferred and audience != "operator":
            raise AgentError("invalid_arguments", msg("app_defer_checks"))
        if self.store is None and name not in {"settings_check", "settings_show", "health_report", *FILE_INSPECTIONS}:
            raise AgentError("configuration", msg("app_invalid_config"))
        item = REGISTRY.validate(name, arguments, audience, deferred)
        context = AUDIT_INTERFACE.set(interface)
        audience_context = CALL_AUDIENCE.set(audience)
        binding = None
        try:
            if (name not in {"run_worker_once", "health_report"}
                    and (self.call_config.bound.get() is None or audience == "chat")):
                if name in FILE_INSPECTIONS and not (name == "preview_naming" and arguments.get("job_id")):
                    binding = self.call_config.bound.set(self.settings_file.inspection_config(check_hardlinks=False))
                else:
                    if self.store is not None and name != "settings_check":
                        self.reload_setup(read_only=item.effect == "read")
                    binding = self.call_config.bound.set(self.settings_file.config)
            if item.effect != "read":
                self.settings_file.require_current_mount()
            try:
                result = getattr(self, name)(**arguments)
            except Exception as exc:
                if item.effect == "mutate":
                    self.store.audit(name, f"failed:{getattr(exc, 'code', None) or type(exc).__name__}")
                raise
            if item.effect == "mutate" and name not in SCHEDULING | {
                    "approve_setup", "rollback_setup", "discard_setup", "settings_update", "settings_revert", "delete_chat_session"}:
                self.store.audit(name, "invoked")
            elif item.effect == "propose":
                subject, action = name, "invoked"
                if isinstance(result, dict):
                    for key in ("id", "job_id", "proposal_id", "goal_id", "plan_id"):
                        if isinstance(result.get(key), str) and result[key]:
                            subject, action = result[key], name
                            break
                self.store.audit(subject, action)
            return result
        finally:
            if binding is not None:
                self.call_config.bound.reset(binding)
            CALL_AUDIENCE.reset(audience_context)
            AUDIT_INTERFACE.reset(context)


REGISTRY = Registry.of(Service)
