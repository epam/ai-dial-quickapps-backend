import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

_BACKGROUND_EXECUTION: ContextVar[bool] = ContextVar("background_execution", default=False)


def is_background_execution() -> bool:
    """Whether the current call runs after its request ended, with no user to talk to."""
    return _BACKGROUND_EXECUTION.get()


@contextmanager
def background_execution() -> Iterator[None]:
    token = _BACKGROUND_EXECUTION.set(True)
    try:
        yield
    finally:
        _BACKGROUND_EXECUTION.reset(token)


_FIRST_CHUNK_CALLBACK: ContextVar[Callable[[], None] | None] = ContextVar(
    "background_first_chunk_callback", default=None
)


@contextmanager
def on_background_first_chunk(callback: Callable[[], None]) -> Iterator[None]:
    """Register what to do when the tool run inside this block receives its first stream chunk."""
    token = _FIRST_CHUNK_CALLBACK.set(callback)
    try:
        yield
    finally:
        _FIRST_CHUNK_CALLBACK.reset(token)


def notify_background_first_chunk() -> None:
    """Fire the registered first-chunk callback once; no-op when none is registered."""
    callback = _FIRST_CHUNK_CALLBACK.get()
    if callback is None:
        return
    _FIRST_CHUNK_CALLBACK.set(None)
    try:
        callback()
    except Exception:
        logging.getLogger(__name__).exception("Background first-chunk callback failed")
