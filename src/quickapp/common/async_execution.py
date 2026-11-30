from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_ASYNC_EXECUTION: ContextVar[bool] = ContextVar("async_execution", default=False)


def is_async_execution() -> bool:
    """Whether the current call runs after its request ended, with no user to talk to."""
    return _ASYNC_EXECUTION.get()


@contextmanager
def async_execution() -> Iterator[None]:
    token = _ASYNC_EXECUTION.set(True)
    try:
        yield
    finally:
        _ASYNC_EXECUTION.reset(token)
