"""Prefetch orchestrator deployment metadata for each chat completion."""

import logging

from aidial_sdk.exceptions import InvalidRequestError
from injector import inject

from quickapp.common import REASONING_EFFORT
from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.deployment_parameter_support import unsupported_parameters
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT
from quickapp.core.agent._orchestrator_static_tools_context import _OrchestratorStaticToolsContext
from quickapp.core.agent.orchestrator_capabilities import OrchestratorCapabilities
from quickapp.core.agent.orchestrator_deployment_cache_service import (
    OrchestratorDeploymentCacheService,
)
from quickapp.dial_core_services.tool_config_service import ToolConfigCoreService

logger = logging.getLogger(__name__)


@inject
class _OrchestratorDeploymentInitializer(CompletionInitializer):
    def __init__(
        self,
        orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT,
        tool_config_service: ToolConfigCoreService,
        orchestrator_deployment_cache: OrchestratorDeploymentCacheService,
        static_tools_context: _OrchestratorStaticToolsContext,
        reasoning_effort: REASONING_EFFORT,
    ) -> None:
        self.__orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT = orchestrator_deployment
        self.__reasoning_effort: REASONING_EFFORT = reasoning_effort
        self.__tool_config_service: ToolConfigCoreService = tool_config_service
        self.__orchestrator_deployment_cache: OrchestratorDeploymentCacheService = (
            orchestrator_deployment_cache
        )
        self._capabilities: OrchestratorCapabilities | None = None
        self._static_tools_context: _OrchestratorStaticToolsContext = static_tools_context

    async def initialize(self) -> None:
        deployment = self.__orchestrator_deployment.deployment_id
        model = await self.__orchestrator_deployment_cache.fetch_metadata(
            self.__tool_config_service.get_deployment_metadata,
            deployment,
        )
        self._capabilities = OrchestratorCapabilities(deployment=model)
        self._validate_request_reasoning_effort()
        self._validate_parameters()
        self._static_tools_context.extend_static_tools(
            ToolConfigCoreService.parse_static_tools_from_info(model)
        )

    def _validate_request_reasoning_effort(self) -> None:
        """Reject a `reasoning_effort` the caller sent that the orchestrator does not advertise.

        Unlike the manifest value, which is dropped with a warning, this one came from the
        caller, so the caller gets the error.
        """
        capabilities = self.capabilities
        if self.__reasoning_effort is None or capabilities.supports_reasoning_effort(
            self.__reasoning_effort
        ):
            return
        supported = capabilities.reasoning_efforts
        detail = (
            f"supported values: {', '.join(supported)}"
            if supported
            else "the model does not support reasoning effort"
        )
        message = (
            f"reasoning_effort '{self.__reasoning_effort}' is not supported by orchestrator model "
            f"'{capabilities.deployment_id}' ({detail})"
        )
        raise InvalidRequestError(message=message, display_message=message)

    def _validate_parameters(self) -> None:
        """Log each configured parameter the deployment does not support.

        `_ChatCompletionConfigBuilder` drops them on the same condition on every model call; the
        log is written here so it appears once per request rather than once per iteration.
        """
        capabilities = self.capabilities
        parameters = self.__orchestrator_deployment.parameters.model_dump(exclude_none=True)
        for name in unsupported_parameters(parameters, capabilities.features):
            logger.warning(
                "Configured %s is not supported by deployment %s; dropping it",
                name,
                capabilities.deployment_id,
            )

    @property
    def capabilities(self) -> OrchestratorCapabilities:
        if self._capabilities is None:
            raise RuntimeError(
                "OrchestratorCapabilities accessed before "
                "_OrchestratorDeploymentInitializer.initialize() ran"
            )
        return self._capabilities
