"""The orchestrator models a user may pick, as advertised through `/configuration`."""

import asyncio
import logging

from injector import inject
from pydantic import BaseModel, ConfigDict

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
class OrchestratorModelOptions(BaseInitializer):
    """Request-scoped list of the models offered to the requesting user.

    A configuration initializer: it prefetches the options (access check and display titles) once
    `/configuration` is resolved. Completion requests never need it, so they never build it.
    """

    def __init__(
        self,
        app_config: ApplicationConfig,
        access: DeploymentAccess,
        tool_config_service: ToolConfigCoreService,
        deployment_cache: OrchestratorDeploymentCacheService,
    ) -> None:
        self.__config = app_config.orchestrator
        self.__access: DeploymentAccess = access
        self.__tool_config_service: ToolConfigCoreService = tool_config_service
        self.__deployment_cache: OrchestratorDeploymentCacheService = deployment_cache
        self.__options: list[OrchestratorModelOption] = []

    @property
    def options(self) -> list[OrchestratorModelOption]:
        """The models offered to the requesting user. Empty unless `initialize` ran."""
        return self.__options

    @property
    def default_option_id(self) -> str | None:
        """The preselected model: the default entry, else the first accessible one."""
        if not self.__options:
            return None
        default_id = self.__config.default_deployment.deployment_id
        offered = {o.deployment_id for o in self.__options}
        return default_id if default_id in offered else self.__options[0].deployment_id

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
        except Exception as e:  # a label is cosmetic; never fail /configuration on it
            logger.warning(
                "Could not load the display name of deployment %s (%s); using its id",
                deployment.deployment_id,
                type(e).__name__,
            )
            return deployment.deployment_id
        name = metadata.display_name
        return name if isinstance(name, str) and name else deployment.deployment_id
