class ModelOutputTruncatedException(RuntimeError):

    def __init__(self, tool_name: str | None = None, argument: str | None = None):
        self.target: str | None = None
        if tool_name is None:
            cause = ", so its response was cut off. Please ask for a shorter answer"
        else:
            argument_part = f"the `{argument}` argument of " if argument else ""
            self.target = f"{argument_part}the `{tool_name}` tool call"
            cause = (
                f" while writing {self.target}, so the tool was not run. "
                "Please ask for less content in one step"
            )
        super().__init__(
            f"The AI model reached its output token limit (max_tokens){cause}, "
            "or contact your administrator to raise the limit."
        )
