import json
import logging
import os
from enum import Enum
from pathlib import Path

from pydantic import SecretStr
from pydantic.type_adapter import TypeAdapter

from quickapp.config.application import (
    ApplicationConfig,
    Features,
    OrchestratorConfig,
    OrchestratorDeploymentConfig,
)
from quickapp.config.context import Context
from quickapp.config.dial_deployment import DialDeploymentParameters
from quickapp.config.dial_files import DialFilesConfig
from quickapp.config.hooks import HookConfig
from quickapp.config.orchestrator_attachment_strategy import LazyOnDemandAttachmentStrategy
from quickapp.config.prompt import PredefinedSystemPromptConfig
from quickapp.config.toolsets.toolset import ToolSet
from tests.integration_tests.test_runner.stub_deployment import STUB_DEPLOYMENT_ID, STUB_TOOL_NAME
from tests.integration_tests.test_runner.test_tool_set_rest import TestToolSetRest

logger = logging.getLogger(__name__)

file_sets = {
    "integration": ["test_tool_set_chat_hub", "test_tool_set_py_interpreter", "test_mcp_tool"],
    "integration_simple": ["test_tool_set_chat_hub"],
    "e2e": ["test_tool_set_chat_hub", "test_tool_set_py_interpreter"],
    "lazy_admin_context": [],
    "empty": [],
}


class SimilarityThreshold(Enum):
    DEFAULT = 0.9
    STRICT = 0.95
    LENIENT = 0.8


class TestDialCoreConfig:
    APP_NAME: str = os.getenv("DIAL_APP_NAME", "quick_app_2")  # used for telemetry
    APP_DEPLOYMENT_V2_NAME: str = os.getenv("APP_DEPLOYMENT_NAME", "quick_app_2")
    REMOTE_DIAL_URL: str = os.getenv("DIAL_URL", "http://localhost:8090")
    REMOTE_DIAL_API_KEY: str = os.getenv("DIAL_API_KEY", "dial_api_key")
    REMOTE_DIAL_API_KEY_SECRET = SecretStr(REMOTE_DIAL_API_KEY)
    LOG_LEVEL: str = os.getenv("DIAL_LOG_LEVEL", "INFO")
    MAX_MODEL_RETRIES: int = int(os.getenv("MAX_MODEL_RETRIES", 3))


class TestConfig:
    API_ENDPOINTS = {
        'CHAT_COMPLETIONS': '/openai/deployments/quick_apps2/chat/completions?api-version=2025-01-01-preview'
    }

    # MOCK_DIAL_CORE_PORT = int(os.getenv("MOCK_DIAL_CORE_PORT", "8081"))
    MOCK_DIAL_CORE_URL = "http://localhost:"

    DEFAULT_MODEL = os.getenv("MODEL", "gpt4_1")  # "gpt4o", "claude35", "claude37"

    PY_INTERPRETER_URL = os.getenv("PY_INTERPRETER_URL")
    PY_INTERPRETER_API_KEY = SecretStr(
        os.getenv("PY_INTERPRETER_API_KEY", TestDialCoreConfig.REMOTE_DIAL_API_KEY)
    )

    WARNING_MESSAGE = "No cached value found, this means that something was changed in the logic"
    FAILURE_MESSAGE = "Rerun locally the test with REFRESH=True to renew cached LLM responses"

    @classmethod
    def create_app_configuration(
        cls,
        toolsets: list[ToolSet],
        model: str,
        contexts: list[Context] | None = None,
        attachment_strategy: LazyOnDemandAttachmentStrategy | None = None,
        hooks: list[HookConfig] | None = None,
    ) -> ApplicationConfig:
        temperature = 0
        if "gemini" in model:
            template = "gemini_prompt"
        elif "claude" in model:
            template = "anthropic_prompt"
            if "5" in model:
                temperature = None
        else:
            if "gpt-5" in model:
                temperature = 1
            template = "gpt_prompt"

        return ApplicationConfig(
            orchestrator=OrchestratorConfig(
                deployments=[
                    OrchestratorDeploymentConfig(
                        deployment_id=model,
                        default=True,
                        parameters=DialDeploymentParameters(temperature=temperature),
                    )
                ],
                system_prompt=PredefinedSystemPromptConfig(template=template),
                attachment_strategy=attachment_strategy,
            ),
            contexts=list(contexts or []),
            tool_sets=toolsets,
            hooks=hooks,
            features=Features(dial_files=DialFilesConfig()),
        )

    @classmethod
    def load_tools_config(
        cls,
        port: int,
        config_file_set: str = "e2e",
        include_rest_toolset: bool = True,
    ) -> list[ToolSet]:
        files_list = file_sets.get(config_file_set) or []
        tool_set_list: list[ToolSet] = []
        for file in files_list:
            file_path = Path(__file__).parent / f"{file}.json"
            data = json.loads(file_path.read_text())
            tool_set: ToolSet = TypeAdapter(ToolSet).validate_python(data)
            tool_set_list.append(tool_set)
        if include_rest_toolset:
            tool_set_list.append(TestToolSetRest.get_rest_toolset(port=port))
        return tool_set_list

    @classmethod
    def get_usage_stub_toolset(
        cls, deployment_id: str = STUB_DEPLOYMENT_ID, tool_name: str = STUB_TOOL_NAME
    ) -> ToolSet:
        """Toolset with one deployment tool served by a stub deployment of the cache middleware."""
        return TypeAdapter(ToolSet).validate_python(
            {
                "name": f"usage-stub-{tool_name}",
                "description": "Deployment tool that reports its token usage",
                "type": "dial-deployment",
                "tools": [
                    {
                        "type": "deployment-tool",
                        "deployment": {"deployment_id": deployment_id},
                        "open_ai_tool": {
                            "type": "function",
                            "function": {
                                "name": tool_name,
                                "description": "Answers a short question. Use it whenever the user asks you to.",
                                "parameters": {
                                    "type": "object",
                                    "properties": {
                                        "query": {"type": "string", "description": "The question."}
                                    },
                                    "required": ["query"],
                                },
                            },
                        },
                    }
                ],
            }
        )

    @classmethod
    def get_mock_dial_core_url(cls, mock_dial_core_port):
        url = TestConfig.MOCK_DIAL_CORE_URL + str(mock_dial_core_port)
        logger.debug(f"Build dial_core mock url:{url}")
        return url
