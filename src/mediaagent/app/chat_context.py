"""The active operator chat turn, which chat-only capabilities such as submit_organization require."""

from contextvars import ContextVar
from dataclasses import dataclass

from ..errors import AgentError


@dataclass(frozen=True)
class OperatorTurn:
    message: str
    execution: str | None
    key: str
    settings: dict | None = None


CHAT_TURN: ContextVar[OperatorTurn | None] = ContextVar("mediaagent_operator_turn", default=None)


def active_turn():
    turn = CHAT_TURN.get()
    if turn is None:
        raise AgentError("permission_denied", "This tool requires an active operator chat turn")
    return turn
