import logging

from fastapi import FastAPI
from injector import Injector, Module

from quickapp.agent_hooks.agent_hooks_module import AgentHooksModule
from quickapp.attachment_processing.attachment_processing_module import AttachmentProcessingModule
from quickapp.common.feature_settings import FeatureSettings
from quickapp.common.preview import is_preview_module
from quickapp.config.logging_config import LoggingConfig
from quickapp.config.logging_settings import LoggingSettings
from quickapp.configuration_support import ConfigurationSupportApiModule
from quickapp.core import core_module
from quickapp.dial_app_tooling import DialAppToolingModule
from quickapp.dial_core_services.dial_core_services_module import DialCoreServicesModule
from quickapp.dial_deployment_tooling import DialDeploymentToolingModule
from quickapp.dial_files_tooling.dial_files_tooling_module import DialFilesToolingModule
from quickapp.internal_tooling.internal_tooling_module import InternalToolModule
from quickapp.mcp_tooling import MCPToolingModule
from quickapp.orchestrator_attachment_strategies.lazy_on_demand.lazy_on_demand_strategy_module import (
    LazyOnDemandStrategyModule,
)
from quickapp.predefined_tooling import PredefinedToolingModule
from quickapp.project.project_module import ProjectModule
from quickapp.representation_tooling.representation_tooling_module import (
    RepresentationToolingModule,
)
from quickapp.rest_api_tooling import RestApiToolingModule
from quickapp.shared import shared_module
from quickapp.skills.skills_di import skills_module
from quickapp.starters.starters_module import StartersModule
from quickapp.task_tooling import TaskToolingModule
from quickapp.timestamp_tooling.timestamp_module import TimestampModule
from quickapp.tool_discovery.tool_discovery_module import ToolDiscoveryModule
from quickapp.untrusted_content.untrusted_content_module import UntrustedContentModule
from quickapp.web_tooling.web_tooling_module import WebToolingModule


class AppFactory:
    """
    Factory class to create and configure the FastAPI application with dependency injection.
    """

    @staticmethod
    def build_di_modules() -> list[Module]:
        modules: list[Module] = [
            *core_module,
            *shared_module,
            ProjectModule(),
            PredefinedToolingModule(),
            RestApiToolingModule(),
            DialDeploymentToolingModule(),
            DialAppToolingModule(),
            MCPToolingModule(),
            InternalToolModule(),
            StartersModule(),
            ConfigurationSupportApiModule(),
            DialCoreServicesModule(),
            AttachmentProcessingModule(),
            LazyOnDemandStrategyModule(),
            # ToolDiscoveryModule is registered before skills_module so its tool_search prompt
            # hint (when active) lands immediately ahead of the <available_skills> block in the
            # aggregated system prompt (list[PromptPartProvider] preserves module registration order).
            ToolDiscoveryModule(),
            *skills_module,
            TimestampModule(),
            UntrustedContentModule(),
            AgentHooksModule(),
            DialFilesToolingModule(),
            WebToolingModule(),
            RepresentationToolingModule(),
            TaskToolingModule(),
        ]
        if FeatureSettings().enable_preview_features:
            logging.getLogger(__name__).info(
                "Preview features are enabled (ENABLE_PREVIEW_FEATURES=true). "
                "Preview modules and config fields are active."
            )
        else:
            modules = [m for m in modules if not is_preview_module(m)]
        return modules

    @staticmethod
    def create() -> FastAPI:
        LoggingConfig(settings=LoggingSettings())
        injector = Injector(AppFactory.build_di_modules())
        app = injector.get(FastAPI)
        return app
