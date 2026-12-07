"""Resolve which orchestrator deployment runs a request, and which ones to offer to the user."""

import asyncio
import logging

from aidial_sdk.exceptions import InvalidRequestError
from injector import inject
from pydantic import BaseModel, ConfigDict

from quickapp.common import ORCHESTRATOR_MODEL_PICK
from quickapp.common.base_initializer import BaseInitializer
from quickapp.config.application import ApplicationConfig, OrchestratorDeploymentConfig
from quickapp.core.agent.orchestrator_deployment_cache_service import (
    OrchestratorDeploymentCacheService,
)
from quickapp.dial_core_services.tool_config_service import ToolConfigCoreService
from quickapp.shared.user_access import DeploymentAccess

logger = logging.getLogger(__name__)


class OrchestratorModelOption(BaseModel):
    """A model the user may pick: the deployment id and the label shown for it."""

    model_config = ConfigDict(frozen=True)

    deployment_id: str
    title: str


@inject
class OrchestratorModelResolver(BaseInitializer):
    """Request-scoped owner of the effective orchestrator deployment.

    Every reader of the orchestrator deployment (capability checks, the model call config, the
    client, logs) goes through `deployment`, so they all describe the model that actually runs.
    `ApplicationConfig` stays immutable and shared.

    As a configuration initializer it also prefetches the options `/configuration` advertises.
    """

    def __init__(
        self,
        app_config: ApplicationConfig,
        pick: ORCHESTRATOR_MODEL_PICK,
        access: DeploymentAccess,
        tool_config_service: ToolConfigCoreService,
        deployment_cache: OrchestratorDeploymentCacheService,
    ) -> None:
        self.__config = app_config.orchestrator
        self.__pick: str | None = pick
        self.__access: DeploymentAccess = access
        self.__tool_config_service: ToolConfigCoreService = tool_config_service
        self.__deployment_cache: OrchestratorDeploymentCacheService = deployment_cache
        self.__options: list[OrchestratorModelOption] | None = None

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

    @property
    def options(self) -> list[OrchestratorModelOption]:
        """The models offered to the requesting user. Empty unless `initialize` ran."""
        return self.__options or []

    @property
    def default_option_id(self) -> str | None:
        """The preselected model: the default entry, else the first accessible one."""
        if not self.options:
            return None
        default_id = self.__config.default_deployment.deployment_id
        offered = {o.deployment_id for o in self.options}
        return default_id if default_id in offered else self.options[0].deployment_id

    async def initialize(self) -> None:
        deployments = self.__config.deployments
        if len(deployments) < 2:
            self.__options = []
            return
        accessible = [d for d in deployments if await self.__access.is_accessible(d.deployment_id)]
        titles = await asyncio.gather(*(self.__title(d) for d in accessible))
        self.__options = [
            OrchestratorModelOption(deployment_id=d.deployment_id, title=title)
            for d, title in zip(accessible, titles)
        ]

    async def __title(self, deployment: OrchestratorDeploymentConfig) -> str:
        if deployment.display_name:
            return deployment.display_name
        try:
            metadata = await self.__deployment_cache.fetch_metadata(
                self.__tool_config_service.get_deployment_metadata, deployment.deployment_id
            )
        except (
            Exception
        ) as e:  # noqa: BLE001 - a label is cosmetic; never fail /configuration on it
            logger.warning(
                "Could not load the display name of deployment %s (%s); using its id",
                deployment.deployment_id,
                type(e).__name__,
            )
            return deployment.deployment_id
        name = metadata.display_name
        return name if isinstance(name, str) and name else deployment.deployment_id

    def __not_available(self) -> InvalidRequestError:
        message = f"Orchestrator model '{self.__pick}' is not available for this application"
        return InvalidRequestError(message=message, display_message=message)
