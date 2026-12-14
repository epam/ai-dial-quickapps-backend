from injector import Module

from quickapp.core.agent.agent_module import AgentModule
from quickapp.core.application import AppModule
from quickapp.core.orchestrator_model import OrchestratorModelModule

core_module: list[Module] = [
    AppModule(),
    AgentModule(),
    OrchestratorModelModule(),
]

__all__ = ["core_module"]
