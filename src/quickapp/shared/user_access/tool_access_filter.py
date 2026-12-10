from injector import inject

from quickapp.config.application import ApplicationConfig
from quickapp.shared.user_access.deployment_access import DeploymentAccess


@inject
class ToolAccessFilter:
    """Request-scoped check of configured tools against what DIAL Core lets the user call.

    Inert (everything is accessible) unless ``features.tool_access_filter.enabled`` is set.
    Otherwise delegates to `DeploymentAccess`, which queries DIAL Core lazily, once per request,
    and fails open when DIAL Core cannot be queried.
    """

    def __init__(self, app_config: ApplicationConfig, deployment_access: DeploymentAccess):
        tool_access_filter = app_config.features.tool_access_filter if app_config.features else None
        self.__enabled: bool = tool_access_filter is not None and tool_access_filter.enabled
        self.__deployment_access: DeploymentAccess = deployment_access

    async def is_accessible(self, deployment_id: str) -> bool:
        if not self.__enabled:
            return True
        return await self.__deployment_access.is_accessible(deployment_id)
