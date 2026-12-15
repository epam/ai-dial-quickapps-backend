from abc import ABC, abstractmethod

from quickapp.common.initialization_issue import InitializationIssue


class BlockingInitializationError(Exception, ABC):
    """Raised when initialization cannot continue; the request stops after the issues
    collected so far are rendered. Expected, non-blocking problems are returned as
    ``InitializationIssue`` values instead.
    """

    @abstractmethod
    def to_issue(self) -> InitializationIssue:  # pragma: no cover
        ...
