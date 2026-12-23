from quickapp.common.state_key_stripper import StateKeyStripper
from quickapp.core.agent.models import STATE_KEY_CONTEXT_USAGE


class _ContextUsageStateStripper(StateKeyStripper):
    """Hides the client-facing `context_usage` state of earlier turns from the orchestrator model."""

    def __init__(self) -> None:
        super().__init__(STATE_KEY_CONTEXT_USAGE)
