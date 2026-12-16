from abc import ABC, abstractmethod
from enum import Enum
from typing import ClassVar

import httpx


class RecoveryDecision(Enum):
    """What a ``ResponseRecovery`` decides about a refused response."""

    NOT_MINE = "not_mine"
    """Not this handler's case: the next handler decides."""
    GIVE_UP = "give_up"
    """This handler's case, but nothing helps: the caller gets the original response."""
    REPEAT = "repeat"
    """Fixed: the request is sent once more."""


class ResponseRecovery(ABC):
    """A Core refusal that the app can recover from, for example by asking the user.

    Handlers are bound as a request-scoped ``list[ResponseRecovery]`` and run by
    ``RecoveringHttpClient`` in their binding order; the first decision other than ``NOT_MINE``
    wins. A handler only decides: the client repeats the request, at most once per call.
    """

    statuses: ClassVar[frozenset[int]]
    """The response statuses this handler looks at. The body is read only for these."""

    @abstractmethod
    async def recover(self, response: httpx.Response) -> RecoveryDecision:
        """Decide about ``response``, whose body is already read.

        Must not consume or close the response, and must return ``NOT_MINE`` for anything that is
        not this handler's case. A handler that asks the user goes through
        ``ClientChannelQuestions.ask_once``.
        """
