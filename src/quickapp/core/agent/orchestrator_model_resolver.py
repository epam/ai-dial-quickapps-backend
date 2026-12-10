"""Resolve which orchestrator deployment runs a request."""

from aidial_sdk.exceptions import InvalidRequestError
from injector import inject

from quickapp.common import ORCHESTRATOR_MODEL_PICK
from quickapp.config.application import ApplicationConfig, OrchestratorDeploymentConfig
from quickapp.shared.user_access import DeploymentAccess


@inject
class OrchestratorModelResolver:
    """Request-scoped owner of the effective orchestrator deployment.

    Every reader of the orchestrator deployment (capability checks, the model call config, the
    client, logs) goes through `deployment`, so they all describe the model that actually runs.
    `ApplicationConfig` stays immutable and shared. The options `/configuration` advertises live in
    `OrchestratorModelOptions`.
    """

    def __init__(
        self,
        app_config: ApplicationConfig,
        pick: ORCHESTRATOR_MODEL_PICK,
        access: DeploymentAccess,
    ) -> None:
        self.__config = app_config.orchestrator
        self.__pick: str | None = pick
        self.__access: DeploymentAccess = access

    @property
    def deployment(self) -> OrchestratorDeploymentConfig:
        """The entry the request runs on: the user's pick, else the default.

        Raises `InvalidRequestError` for a pick that is not in the manifest list. Access is
        checked separately by `verify_access`, which needs Core.
        """
        if self.__pick is None:
            return self.__config.default_deployment
        for candidate in self.__config.deployments:
            if candidate.deployment_id == self.__pick:
                return candidate
        raise self.__not_available()

    async def verify_access(self) -> None:
        """Reject a pick the user cannot access. A no-op without a pick or for the default."""
        deployment = self.deployment
        if self.__pick is None or deployment.default:
            return
        if not await self.__access.is_accessible(deployment.deployment_id):
            raise self.__not_available()

    def __not_available(self) -> InvalidRequestError:
        message = f"Orchestrator model '{self.__pick}' is not available for this application"
        return InvalidRequestError(message=message, display_message=message)
