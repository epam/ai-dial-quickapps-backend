import asyncio
import logging

import httpx
from injector import inject

from quickapp.dial_core_services.deployment_names_service import DeploymentNamesCoreService
from quickapp.shared.user_access.tool_access_filter import _normalize

logger = logging.getLogger(__name__)


@inject
class DeploymentAccess:
    """Request-scoped check of a deployment against what DIAL Core lets the user call.

    Unlike `ToolAccessFilter` it is not opt-in: it backs the orchestrator model picker, which must
    never offer or run a model the user cannot access. Queries DIAL Core lazily, once per request.
    Fails open when DIAL Core cannot be queried, because DIAL Core still enforces access when the
    model is called.
    """

    def __init__(self, deployment_names_service: DeploymentNamesCoreService):
        self.__deployment_names_service: DeploymentNamesCoreService = deployment_names_service
        self.__task: asyncio.Task[frozenset[str] | None] | None = None

    async def is_accessible(self, deployment_id: str) -> bool:
        if self.__task is None:
            self.__task = asyncio.create_task(self.__resolve())
        accessible_ids = await self.__task
        return accessible_ids is None or _normalize(deployment_id) in accessible_ids

    async def __resolve(self) -> frozenset[str] | None:
        try:
            names = await self.__deployment_names_service.list_names()
        except (httpx.HTTPError, ValueError) as e:
            logger.warning(
                "Could not load accessible deployments (%s); treating all as accessible",
                type(e).__name__,
            )
            return None
        return frozenset(_normalize(name) for name in names)
