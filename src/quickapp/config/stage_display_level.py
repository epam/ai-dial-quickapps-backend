from enum import Enum


class StageDisplayLevel(str, Enum):
    NONE = "none"
    ERROR = "error"
    INFO = "info"
    DEBUG = "debug"
