from fastapi_injector import request_scope
from injector import Binder, Module

from .deployment_access import DeploymentAccess
from .tool_access_filter import ToolAccessFilter


class UserAccessModule(Module):
    """DI bindings for per-user access checks: tool filtering (opt-in per app) and deployments."""

    def configure(self, binder: Binder) -> None:
        binder.bind(ToolAccessFilter, to=ToolAccessFilter, scope=request_scope)
        binder.bind(DeploymentAccess, to=DeploymentAccess, scope=request_scope)
