import logging

from fastapi_injector import request_scope
from injector import AssistedBuilder, Binder, Module, multiprovider, provider, singleton

from quickapp.common import (
    ACCEPT_LANGUAGE,
    DIAL_API_KEY,
    DIAL_BEARER,
    TIMEZONE_HEADER_VALUE,
    ForwardedHeaders,
    StagedBaseTool,
)
from quickapp.common.preview import preview_module
from quickapp.config.application import ORCHESTRATOR_DEPLOYMENT, ApplicationConfig
from quickapp.config.run_task import RunTaskConfig
from quickapp.task_tooling._run_task_settings import RunTaskSettings
from quickapp.task_tooling._run_task_tool import RunTaskTool
from quickapp.task_tooling._task_runner import TaskCaller, TaskRunner
from quickapp.task_tooling._task_semaphore import TaskSemaphore
from quickapp.task_tooling._task_stage_wrapper import TaskStageWrapper
from quickapp.task_tooling._tool_catalogue import DelegableToolNames
from quickapp.task_tooling._tool_config import RUN_TASK_TOOL_CONFIG

logger = logging.getLogger(__name__)


@preview_module
class TaskToolingModule(Module):
    """The built-in ``internal_run_task`` tool: delegated tasks run in-process."""

    def configure(self, binder: Binder) -> None:
        binder.bind(RunTaskSettings, to=RunTaskSettings, scope=singleton)
        # Per request: parallel run_task calls in one turn share the cap; turns don't compete.
        binder.bind(TaskSemaphore, to=TaskSemaphore, scope=request_scope)
        binder.bind(TaskRunner, to=TaskRunner, scope=request_scope)
        binder.bind(DelegableToolNames, to=DelegableToolNames, scope=request_scope)
        binder.bind(TaskStageWrapper, to=TaskStageWrapper)
        logger.debug("TaskTooling module configuration completed")

    @provider
    def _provide_run_task_config(self, app_config: ApplicationConfig) -> RunTaskConfig:
        features = app_config.features
        return (features.run_task if features else None) or RunTaskConfig()

    @provider
    def _provide_task_caller(
        self,
        api_key: DIAL_API_KEY,
        bearer: DIAL_BEARER,
        forwarded_headers: ForwardedHeaders,
        accept_language: ACCEPT_LANGUAGE,
        timezone_header_value: TIMEZONE_HEADER_VALUE,
        orchestrator_deployment: ORCHESTRATOR_DEPLOYMENT,
    ) -> TaskCaller:
        return TaskCaller(
            api_key=api_key,
            bearer=bearer,
            forwarded_headers=forwarded_headers,
            accept_language=accept_language,
            timezone_header_value=timezone_header_value,
            orchestrator_model=orchestrator_deployment.deployment_id,
        )

    @multiprovider
    def _provide_run_task_tools(
        self,
        config: RunTaskConfig,
        tool_builder: AssistedBuilder[RunTaskTool],
    ) -> list[StagedBaseTool]:
        if not config.enabled:
            return []
        # No argument transformers: resolving a `file:` reference would paste the file
        # into the prompt. The task reads files itself through the attachment readers.
        return [
            tool_builder.build(
                tool_config=RUN_TASK_TOOL_CONFIG,
                name=RUN_TASK_TOOL_CONFIG.open_ai_tool.function.name,
                description=RUN_TASK_TOOL_CONFIG.open_ai_tool.function.description,
            )
        ]
