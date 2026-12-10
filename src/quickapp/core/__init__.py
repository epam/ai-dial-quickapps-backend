from injector import Module

from quickapp.core.agent.agent_module import AgentModule
from quickapp.core.agent.orchestrator_model_configuration_module import (
    OrchestratorModelConfigurationModule,
)
from quickapp.core.application import AppModule

core_module: list[Module] = [
    AppModule(),
    AgentModule(),
    OrchestratorModelConfigurationModule(),
]

__all__ = ["core_module"]
