from aidial_sdk.chat_completion import Message

from quickapp.common.abstract.base_transformer import PreInvocationTransformer


class StateKeyStripper(PreInvocationTransformer):
    """Hides one `custom_content.state` key from the orchestrator model.

    The key is removed from copies of the affected messages, the canonical history keeps it. State
    that becomes empty is dropped, and so is a `custom_content` that ends up with nothing in it, so
    no empty `state: {}` reaches the model.
    """

    def __init__(self, key: str) -> None:
        self.__key = key

    def transform(self, messages: list[Message]) -> list[Message]:
        return [self.__strip(message) for message in messages]

    def __strip(self, message: Message) -> Message:
        custom = message.custom_content
        if custom is None or not isinstance(custom.state, dict):
            return message
        if self.__key not in custom.state:
            return message
        state = {k: v for k, v in custom.state.items() if k != self.__key}
        stripped = custom.model_copy(update={"state": state or None})
        has_content = stripped.model_dump(exclude_none=True) != {}
        return message.model_copy(update={"custom_content": stripped if has_content else None})
