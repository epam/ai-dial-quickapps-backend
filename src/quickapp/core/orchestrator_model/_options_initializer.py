"""The orchestrator models a user may pick, as advertised through `/configuration`."""

import asyncio
import logging

import httpx
from aidial_client import DialException
from injector import inject
from pydantic import BaseModel, ConfigDict

from quickapp.common.base_initializer import ConfigurationInitializer
from quickapp.common.exceptions import OrchestratorInitializationException
from quickapp.common.localized_string import resolve_localized
from quickapp.config.application import (
    ApplicationConfig,
    OrchestratorConfig,
    OrchestratorDeploymentConfig,
)
from quickapp.core.agent import OrchestratorDeploymentCacheService
from quickapp.dial_core_services.tool_config_service import ToolConfigCoreService
from quickapp.shared.user_access import DeploymentAccess

logger = logging.getLogger(__name__)

_LABEL_ERRORS = (DialException, httpx.HTTPError, RuntimeError, OrchestratorInitializationException)


class _OrchestratorModelOption(BaseModel):
    """A model the user may pick: the deployment id and the label shown for it."""

    model_config = ConfigDict(frozen=True)

    deployment_id: str
    title: str


@inject
class _OrchestratorModelOptionsInitializer(ConfigurationInitializer):
    """Request-scoped list of the models offered to the requesting user.

    It prefetches the options (access check and display titles) once `/configuration` is
    resolved. Completion requests never need it, so they never build it.

    The default entry is always offered, accessible or not: a request without a pick runs on it,
    so the picker must not preselect anything else. If the user cannot access it, DIAL Core
    refuses the call and the user gets the regular "no permission" error.
    """

    def __init__(
        self,
        app_config: ApplicationConfig,
        access: DeploymentAccess,
        tool_config_service: ToolConfigCoreService,
        deployment_cache: OrchestratorDeploymentCacheService,
    ) -> None:
        self.__config: OrchestratorConfig = app_config.orchestrator
        self.__access: DeploymentAccess = access
        self.__tool_config_service: ToolConfigCoreService = tool_config_service
        self.__deployment_cache: OrchestratorDeploymentCacheService = deployment_cache
        self.__options: list[_OrchestratorModelOption] = []

    @property
    def options(self) -> list[_OrchestratorModelOption]:
        """The models offered to the requesting user. Empty unless `initialize` ran."""
        return self.__options

    @property
    def default_option_id(self) -> str:
        """The preselected model: always the manifest default."""
        return self.__config.default_deployment.deployment_id

    async def initialize(self) -> None:
        deployments = self.__config.deployments
        if len(deployments) < 2:
            return
        offered = [
            d
            for d in deployments
            if d.default or await self.__access.is_accessible(d.deployment_id)
        ]
        titles = await asyncio.gather(*(self.__title(d) for d in offered))
        self.__options = [
            _OrchestratorModelOption(deployment_id=d.deployment_id, title=title)
            for d, title in zip(offered, titles)
        ]

    async def __title(self, deployment: OrchestratorDeploymentConfig) -> str:
        if deployment.display_name:
            return deployment.display_name
        try:
            metadata = await self.__deployment_cache.fetch_metadata(
                self.__tool_config_service.get_deployment_metadata, deployment.deployment_id
            )
        # A label is cosmetic: whatever the fetch raises, never fail /configuration.
        except _LABEL_ERRORS as e:
            logger.warning(
                "Could not load the display name of deployment %s (%s); using its id",
                deployment.deployment_id,
                type(e).__name__,
            )
            return deployment.deployment_id
        name = metadata.display_name
        if isinstance(name, dict):
            name = resolve_localized(name)
        return name or deployment.deployment_id
