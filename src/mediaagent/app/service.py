"""The Service facade, the capability REGISTRY and invoke, the single entry point for every interface.

Service combines the application services by multiple inheritance and owns the shared attributes they rely
on: config, integrations, store, goals, setup_active, files, executor and router.
"""

from ..capabilities import Registry
from ..config import Config
from ..errors import AgentError
from ..library.execution import Executor
from ..library.files import Files
from ..intelligence import Router
from ..integrations import BuiltinIntegrations, Integrations
from ..store.store import AUDIT_INTERFACE, Store
from ..store.goal_store import GoalStore
from .chat import ChatWorkers
from .goals import GoalService
from .configuration import ConfigurationService
from .inspection import InspectionService
from .downloads import DownloadService
from .planning import PlanningService
from .library import LibraryService
from .overview import OverviewService
from .subtitles import SubtitleService
from .tasks import TaskService
from .uploads import UploadService
from .worker import WorkerService


# Calling interface recorded in the audit table, by registry audience.
INTERFACES = {"operator": "cli", "mcp": "mcp", "web": "web", "chat": "chat", "planner": "planner", "goal": "goal"}
# Internal scheduling capabilities run every serve round. A successful call gets no row of its own, so idle
# workers do not grow the audit table; the state changes they make are audited where they happen.
SCHEDULING = frozenset({"tick", "run_worker_once", "dispatch_harness_goal"})


class Service(ConfigurationService, InspectionService, DownloadService, PlanningService,
              LibraryService, SubtitleService, UploadService, TaskService, WorkerService, GoalService, OverviewService):
    """Shared application entry point for the CLI, MCP, and internal workflows."""

    def __init__(self, config, integrations: Integrations | None = None):
        self.config = config
        self.integrations = integrations if integrations is not None else BuiltinIntegrations()
        self.store = Store(config.state)
        self.goals = GoalStore(self.store)
        self.chat_workers = ChatWorkers()
        self.setup_active = {}
        self.config.active_setup = self.setup_active
        self.retire_loaded_credentials()
        self.reload_setup()
        self.files = Files(config)
        self.executor = Executor(config, self.store, self.files)
        self.router = Router(config, lambda name, arguments: self.invoke(name, arguments, "planner"),
                             REGISTRY.schemas("planner"))

    @classmethod
    def from_file(cls, path, integrations: Integrations | None = None):
        """Load the configuration file at path and build the service, so interfaces need not import config."""
        return cls(Config(path), integrations)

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
            raise AgentError("invalid_arguments", "Unknown calling interface")
        if deferred and audience != "operator":
            raise AgentError("invalid_arguments", "Only operator calls may defer argument checks")
        item = REGISTRY.validate(name, arguments, audience, deferred)
        context = AUDIT_INTERFACE.set(interface)
        try:
            self.reload_setup()
            try:
                result = getattr(self, name)(**arguments)
            except Exception as exc:
                if item.effect == "mutate":
                    self.store.audit(name, f"failed:{getattr(exc, 'code', None) or type(exc).__name__}")
                raise
            if item.effect == "mutate" and name not in SCHEDULING:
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
            AUDIT_INTERFACE.reset(context)


REGISTRY = Registry.of(Service)
