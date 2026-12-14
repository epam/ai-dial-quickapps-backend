from enum import Enum


class ClientChannelResult(Enum):
    """Outcome of one client-channel question."""

    SUCCESS = "success"
    DENIED = "denied"
    TIMEOUT = "timeout"
    ERROR = "error"
    NO_CHANNEL = "no_channel"
