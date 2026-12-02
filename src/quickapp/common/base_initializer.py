from abc import ABC, abstractmethod
from enum import Enum
from typing import Annotated, ClassVar

from injector import Injector

from quickapp.common.initialization_issue import InitializationIssue


class InitializerType(str, Enum):
    completion = "completion"
    post_messages = "post_messages"
    configuration = "configuration"
    startup = "startup"


# The BaseInitializer class is an interface for components that handle asynchronous initialization.
# The InitializerType decides when an implementation runs:
# - completion: per request, invoked by _QuickAppCompletion before the BaseAgent implementation is
#   instantiated, so dynamic data can be injected into the dependency container for the classes
#   involved in the agent creation process;
# - post_messages: per request, after the request messages are set (e.g. checks that need the full
#   tool list, which depends on the messages);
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
PostMessagesInitializer = Annotated[BaseInitializer, InitializerType.post_messages]
ConfigurationInitializer = Annotated[BaseInitializer, InitializerType.configuration]
StartupInitializer = Annotated[BaseInitializer, InitializerType.startup]


class IssueCheck(BaseInitializer):
    """Reports issues already computed by a provider, e.g. a config consistency check."""

    def __init__(self, issues: list[InitializationIssue]):
        self._issues = issues

    async def initialize(self) -> list[InitializationIssue]:
        return list(self._issues)


async def invoke_initializers(
    injector: Injector,
    initializer_type: InitializerType,
    issues: list[InitializationIssue] | None = None,
) -> None:
    """Run the initializers in ``order``, appending their issues to ``issues``.

    Errors propagate as raised; issues appended before the error stay in the caller's list.
    """
    initializer_type_to_get = list[Annotated[BaseInitializer, initializer_type]]
    if not injector.binder.has_explicit_binding_for(initializer_type_to_get):
        return
    for initializer in sorted(injector.get(initializer_type_to_get), key=lambda i: i.order):
        found = await initializer.initialize()
        if issues is not None:
            issues.extend(found)
