"""Configuration: file loading and validation (settings) and reviewable setup proposals (proposals).

The loading API is re-exported here so ``from mediaagent.config import Config, AgentError`` keeps working.
Proposals are imported from ``mediaagent.config.proposals`` directly because they depend on files and store.
"""

# AgentError is bound first: settings imports pathspace and topology, which import it from this package.
from ..errors import AgentError as AgentError
from .settings import (
    APPROVALS as APPROVALS,
    EVENTS as EVENTS,
    EXECUTIONS as EXECUTIONS,
    MODES as MODES,
    PERMISSIONS as PERMISSIONS,
    PROPOSABLE_PERMISSIONS as PROPOSABLE_PERMISSIONS,
    Automation as Automation,
    Config as Config,
    ScanSchedule as ScanSchedule,
    Trigger as Trigger,
    parse_destinations as parse_destinations,
    parse_permissions as parse_permissions,
)
