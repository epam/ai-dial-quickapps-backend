from unittest.mock import MagicMock

from aidial_sdk.chat_completion import Message, Role
from fastapi_injector import Injected
from injector import Binder, InstanceProvider, Module, multiprovider
from starlette.testclient import TestClient

from quickapp.attachment_processing._expanded_context_file_urls import ExpandedContextFileUrls
from quickapp.common import StagedBaseTool
from quickapp.common.abstract.base_tool_argument_transformer import ToolArgumentTransformer
from quickapp.common.dial_settings import DialSettings
from quickapp.common.messages_mixin import MessagesMixin
from quickapp.common.perf_timer.perf_timer import PerformanceTimer
from quickapp.common.project_context import PROJECT_CONTEXT
from quickapp.common.stage_close_registry import DeferredStageCloseRegistry
from quickapp.common.tool_names import INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME
from quickapp.config.application import ApplicationConfig, StageDisplayLevel
from quickapp.config.orchestrator_attachment_strategy import LazyOnDemandAttachmentStrategy
from quickapp.core.agent import OrchestratorCapabilities
from quickapp.dial_core_services.dial_file_promoter import DialFilePromoter
from quickapp.orchestrator_attachment_strategies.lazy_on_demand.lazy_on_demand_strategy_module import (
    LazyOnDemandStrategyModule,
)
from quickapp.shared.external_fetch.external_url_fetch_policy_resolver import (
    ExternalUrlFetchPolicyResolver,
)
from quickapp.shared.home_path.home_path_resolver import HomePathResolver
from quickapp.skills import ResolvedSkill, SkillFileReader, SkillsProvider
from quickapp.skills.registry.skills_module import SkillsModule
from quickapp.skills.skill_metadata import SkillMetadata
from tests.unit_tests.common.common import create_app_configuration, create_test_app


class _StubSkillReader(SkillFileReader):
    async def read_bundled_file(self, skill: ResolvedSkill, file_path: str) -> str:
        return "guide content"


class _StubSkillsProvider(SkillsProvider):
    def __init__(self, skills: list[ResolvedSkill]) -> None:
        self._skills = skills

    @property
    def order(self) -> int:
        return 0

    @property
    def display_name(self) -> str:
        return "stub skills"

    @property
    def resolved_skills(self) -> list[ResolvedSkill]:
        return self._skills


def _make_skill_only_app(
    *,
    input_attachment_types: list[str] | None,
    skills: list[ResolvedSkill],
):
    class _SkillOnlyDepsModule(Module):
        def configure(self, binder: Binder) -> None:
            app_config = create_app_configuration([])
            app_config.contexts = []
            app_config.orchestrator.attachment_strategy = LazyOnDemandAttachmentStrategy()
            binder.bind(ApplicationConfig, to=app_config)

            caps = MagicMock(spec=OrchestratorCapabilities)
            caps.input_attachment_types = input_attachment_types
            caps.deployment_id = "test-orchestrator"
            binder.bind(OrchestratorCapabilities, to=caps)

            binder.bind(ExpandedContextFileUrls, to=ExpandedContextFileUrls())

            fetch_policy = MagicMock(spec=ExternalUrlFetchPolicyResolver)
            fetch_policy.is_enabled.return_value = False
            binder.bind(ExternalUrlFetchPolicyResolver, to=fetch_policy)

            binder.bind(DialFilePromoter, to=MagicMock(spec=DialFilePromoter))
            dial_settings = MagicMock(spec=DialSettings)
            dial_settings.url = "https://dial.local"
            binder.bind(DialSettings, to=dial_settings)
            binder.bind(HomePathResolver, to=MagicMock(spec=HomePathResolver))
            binder.bind(PROJECT_CONTEXT, to=InstanceProvider(None))
            binder.bind(PerformanceTimer, to=PerformanceTimer())
            binder.bind(MessagesMixin, to=MagicMock(spec=MessagesMixin))
            binder.bind(DeferredStageCloseRegistry, to=DeferredStageCloseRegistry())
            binder.bind(StageDisplayLevel, to=StageDisplayLevel.INFO)

        @multiprovider
        def _provide_arg_transformers(self) -> list[ToolArgumentTransformer]:
            return []

        @multiprovider
        def _provide_messages(self) -> list[Message]:
            return [Message(role=Role.USER, content="read guide.txt")]

        @multiprovider
        def _provide_stub_skills(self) -> list[SkillsProvider]:
            return [_StubSkillsProvider(skills)]

    return create_test_app([_SkillOnlyDepsModule, SkillsModule, LazyOnDemandStrategyModule])


def _registered_tool_names(app) -> list[str]:
    @app.get("/tools")
    def get_tools(tools: list[StagedBaseTool] = Injected(list[StagedBaseTool])):
        return {"names": [t.name for t in tools]}

    response = TestClient(app).get("/tools")
    assert response.status_code == 200
    return response.json()["names"]


def test_registers_get_content_for_skill_only_app_with_matching_mime() -> None:
    skill = ResolvedSkill(
        url="skills/bucket/my-skill",
        metadata=SkillMetadata(name="my-skill", description="Test skill"),
        content="Skill body",
        files=("guide.txt",),
        reader=_StubSkillReader(),
    )
    app = _make_skill_only_app(input_attachment_types=["text/plain"], skills=[skill])

    tool_names = _registered_tool_names(app)

    assert INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME in tool_names


def test_skips_get_content_for_skill_only_app_when_mime_excluded() -> None:
    skill = ResolvedSkill(
        url="skills/bucket/my-skill",
        metadata=SkillMetadata(name="my-skill", description="Test skill"),
        content="Skill body",
        files=("guide.txt",),
        reader=_StubSkillReader(),
    )
    app = _make_skill_only_app(input_attachment_types=["application/pdf"], skills=[skill])

    tool_names = _registered_tool_names(app)

    assert INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME not in tool_names


def test_skips_get_content_for_skill_without_file_reader() -> None:
    skill = ResolvedSkill(
        url="skills/bucket/my-skill",
        metadata=SkillMetadata(name="my-skill", description="Test skill"),
        content="Skill body",
        files=("guide.txt",),
        reader=None,
    )
    app = _make_skill_only_app(input_attachment_types=["text/plain"], skills=[skill])

    tool_names = _registered_tool_names(app)

    assert INTERNAL_ATTACHMENTS_GET_CONTENT_TOOL_NAME not in tool_names
