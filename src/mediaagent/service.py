from .capabilities import Registry
from .execution import Executor
from .files import Files
from .intelligence import Router
from .integrations import BuiltinIntegrations, Integrations
from .store import Store
from .goal_store import GoalStore
from .service_goals import GoalService
from .service_config import ConfigurationService
from .service_inspection import InspectionService
from .service_downloads import DownloadService
from .service_planning import PlanningService
from .service_library import LibraryService
from .service_subtitles import SubtitleService
from .service_tasks import TaskService


class Service(ConfigurationService, InspectionService, DownloadService, PlanningService,
              LibraryService, SubtitleService, TaskService, GoalService):
    """Shared application entry point for the CLI, MCP, and internal workflows."""

    def __init__(self, config, integrations: Integrations | None = None):
        self.config = config
        self.integrations = integrations if integrations is not None else BuiltinIntegrations()
        self.store = Store(config.state)
        self.goals = GoalStore(self.store)
        self.setup_active = {}
        self.config.active_setup = self.setup_active
        self.reload_setup()
        self.files = Files(config)
        self.executor = Executor(config, self.store, self.files)
        self.router = Router(config, lambda name, arguments: self.invoke(name, arguments, "planner"),
                             REGISTRY.schemas("planner"))

    @property
    def registry(self):
        return REGISTRY

    def invoke(self, name, arguments, audience="operator"):
        """Run a capability for an interface. Arguments are untrusted until the registry checks them."""
        REGISTRY.validate(name, arguments, audience)
        self.reload_setup()
        return getattr(self, name)(**arguments)


REGISTRY = Registry.of(Service)
