import asyncio
import logging
from urllib.parse import unquote

import httpx
from aidial_client import DialException
from injector import inject

from quickapp.dial_core_services.deployment_names_service import DeploymentNamesCoreService

logger = logging.getLogger(__name__)


def _normalize(deployment_id: str) -> str:
    # Core reports URL-quoted ids (``applications/<bucket>/my%20app``); manifests may use either form.
    return unquote(deployment_id).strip("/")


@inject
class DeploymentAccess:
    """Request-scoped check of a deployment against what DIAL Core lets the user call.

    Not opt-in: it backs the orchestrator model picker (which hides non-default models the user
    cannot access) and `ToolAccessFilter` delegates to it. Queries DIAL Core lazily, once per
    request (the instance is request-scoped, so every consumer shares that one query). Fails open
    when DIAL Core cannot be queried, because DIAL Core still enforces access at call time.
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
        except (DialException, httpx.HTTPError, ValueError) as e:
            logger.warning(
                "Could not load accessible deployments (%s); treating all as accessible",
                type(e).__name__,
            )
            return None
        return frozenset(_normalize(name) for name in names)
