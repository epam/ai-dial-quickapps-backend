from aidial_sdk.chat_completion import FunctionCall, ToolCall
from openai.types.chat.chat_completion_chunk import ChoiceDeltaToolCall


class _TextAccumulator:
    """Append-only string buffer that joins parts lazily and caches until the next append."""

    __slots__ = ("_parts", "_cached")

    def __init__(self, initial: str | None = None) -> None:
        self._parts: list[str] = [initial] if initial is not None else []
        self._cached: str | None = initial

    def append(self, chunk: str | None) -> None:
        if chunk is None:
            return
        if chunk or not self._parts:
            self._parts.append(chunk)
            self._cached = None

    def reset(self, value: str | None) -> None:
        self._parts = [value] if value is not None else []
        self._cached = value

    def value(self) -> str | None:
        if self._cached is None and self._parts:
            self._cached = "".join(self._parts)
        return self._cached


class AccumulatedToolCall:
    def __init__(self) -> None:
        self._id_buf = _TextAccumulator()
        self._name_buf = _TextAccumulator()
        self._arguments_buf = _TextAccumulator()

    @property
    def _id(self) -> str | None:
        return self._id_buf.value()

    @_id.setter
    def _id(self, value: str | None) -> None:
        self._id_buf.reset(value)

    @property
    def _name(self) -> str | None:
        return self._name_buf.value()

    @_name.setter
    def _name(self, value: str | None) -> None:
        self._name_buf.reset(value)

    @property
    def _arguments(self) -> str | None:
        return self._arguments_buf.value()

    @_arguments.setter
    def _arguments(self, value: str | None) -> None:
        self._arguments_buf.reset(value)

    @classmethod
    def of(cls, tool_call_id: str, name: str, arguments: str) -> "AccumulatedToolCall":
        """A complete tool call, for code that rewrites a call the model made."""
        call = cls()
        call._id_buf.reset(tool_call_id)
        call._name_buf.reset(name)
        call._arguments_buf.reset(arguments)
        return call

    def __str__(self) -> str:
        return f"AccumulatedToolCall(id={self._id}, name={self._name}, arguments={self._arguments})"

    @property
    def id(self) -> str:
        val = self._id_buf.value()
        if val is None:
            raise ValueError("Tool call id has not been received yet")
        return val

    @property
    def id_or_none(self) -> str | None:
        return self._id_buf.value()

    @property
    def name(self) -> str:
        val = self._name_buf.value()
        if val is None:
            raise ValueError("Tool call name has not been received yet")
        return val

    @property
    def arguments(self) -> str:
        val = self._arguments_buf.value()
        if val is None:
            return "{}"
        return val

    def append_delta(self, delta: ChoiceDeltaToolCall) -> None:
        self._id_buf.append(delta.id)
        if delta.function:
            self._name_buf.append(delta.function.name)
            self._arguments_buf.append(delta.function.arguments)

    def to_sdk_tool_call(self) -> ToolCall:
        return ToolCall(
            id=self.id,
            type="function",
            function=FunctionCall(name=self.name, arguments=self.arguments),
        )

    @staticmethod
    def to_sdk_tool_calls(tool_calls: list["AccumulatedToolCall"] | None) -> list[ToolCall] | None:
        if tool_calls is None:
            return None
        return [tc.to_sdk_tool_call() for tc in tool_calls]
