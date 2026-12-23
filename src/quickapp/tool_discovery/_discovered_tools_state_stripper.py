from quickapp.common.state_key_stripper import StateKeyStripper

# Key that earlier versions wrote into an assistant message's `custom_content.state` to list the
# discovered tools. Nothing writes or reads it any more, but stored conversations still carry it.
DISCOVERED_TOOLS_STATE_KEY: str = "discovered_tools"


class _DiscoveredToolsStateStripper(StateKeyStripper):
    """Hides the legacy `discovered_tools` bookkeeping from the orchestrator model.

    The orchestrator deployment receives messages verbatim, and if it is itself an older QuickApp
    it would read the key and load its own deferred tools from it, so the key must not leave this
    app.
    """

    def __init__(self) -> None:
        super().__init__(DISCOVERED_TOOLS_STATE_KEY)
