from abc import ABC, abstractmethod
from collections.abc import Callable
from enum import Enum
from typing import Annotated, ClassVar

from injector import Injector

from quickapp.common.exceptions.blocking_initialization import BlockingInitializationError
from quickapp.common.initialization_issue import InitializationIssue, InitializationReport


class InitializerType(str, Enum):
    completion = "completion"
    configuration = "configuration"
    startup = "startup"


# The BaseInitializer class is an interface for components that handle asynchronous initialization.
# The InitializerType decides when an implementation runs:
# - completion: per request, invoked by _QuickAppCompletion before the BaseAgent implementation is
#   instantiated, so dynamic data can be injected into the dependency container for the classes
#   involved in the agent creation process;
# - configuration: per request, once the app configuration is resolved;
# - startup: once, when the application starts.
# Teardown at application stop is a separate contract: BaseFinalizer.
class BaseInitializer(ABC):

    # Lower values run earlier. Default 0 means "no preference"; ties are
    # broken by registration order (sort is stable). Producers that other
    # initializers depend on should declare a negative order.
    order: ClassVar[int] = 0

    @abstractmethod
    async def initialize(self) -> list[InitializationIssue]:  # pragma: no cover
        """Return the issues to report; raise ``BlockingInitializationError`` to stop the request."""
        ...


CompletionInitializer = Annotated[BaseInitializer, InitializerType.completion]
ConfigurationInitializer = Annotated[BaseInitializer, InitializerType.configuration]
StartupInitializer = Annotated[BaseInitializer, InitializerType.startup]


class IssueCheck(BaseInitializer):
    """A synchronous check that needs no I/O, e.g. a config consistency check."""

    def __init__(self, check: Callable[[], list[InitializationIssue]]):
        self._check = check

    async def initialize(self) -> list[InitializationIssue]:
        return self._check()


class InitializationCrashed(Exception):
    """An initializer raised unexpectedly; carries the issues collected before it.
    The original error is ``__cause__``."""

    def __init__(self, issues: list[InitializationIssue]):
        super().__init__("Initialization crashed")
        self.issues = issues


async def invoke_initializers(
    injector: Injector, initializer_type: InitializerType
) -> InitializationReport:
    issues: list[InitializationIssue] = []
    initializer_type_to_get = list[Annotated[BaseInitializer, initializer_type]]
    if not injector.binder.has_explicit_binding_for(initializer_type_to_get):
        return InitializationReport()
    for initializer in sorted(injector.get(initializer_type_to_get), key=lambda i: i.order):
        try:
            issues += await initializer.initialize()
        except BlockingInitializationError as e:
            return InitializationReport(issues=[*issues, e.to_issue()], aborted=True)
        except Exception as e:
            raise InitializationCrashed(issues) from e
    return InitializationReport(issues=issues)
