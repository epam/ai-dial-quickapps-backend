from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict

from quickapp.common.completion_inputs import CompletionInputs
from quickapp.common.deployment_usage import DeploymentUsage


class RunStats(BaseModel):
    """What a run did so far; zeros when it never reached the orchestrator."""

    model_config = ConfigDict(frozen=True)

    completion_kind: str = "completed"
    iterations: int = 0
    tool_calls: int = 0
    usage: list[DeploymentUsage] = []


class BaseCompletionRunner(ABC):
    """Runs one completion lifecycle in the current request scope.

    Lets feature modules (e.g. the task runner) drive a run without depending on core.
    """

    @abstractmethod
    async def run(self, inputs: CompletionInputs) -> bool:
        """Run the completion; ``False`` when the manifest could not be resolved."""
        ...

    @property
    @abstractmethod
    def stats(self) -> RunStats:
        """The run's counts, also after ``run`` raised."""
        ...
