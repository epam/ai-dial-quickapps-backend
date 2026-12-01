from unittest.mock import AsyncMock, MagicMock

import pytest

from quickapp.common.initialization_issue import InitializationIssueLevel, SkillIssueKind
from quickapp.config.skill import DialPromptSkillConfig
from quickapp.skills.dial_prompt import _DialPromptSkillsContext
from quickapp.skills.dial_prompt._dial_prompt_skill_initializer import _DialPromptSkillInitializer
from quickapp.skills.skill_resolver import SkillIssue, SkillResolution
from tests.unit_tests.common.common import make_resolved_skill as _resolved


def _make_config_provider(skills: list[DialPromptSkillConfig] | None = None) -> MagicMock:
    config = MagicMock()
    config.skills = skills
    provider = MagicMock()
    provider.get.return_value = config
    return provider


class TestDialPromptSkillInitializer:

    @pytest.mark.asyncio
    async def test_no_skills_is_noop(self):
        resolver = MagicMock()
        resolver.resolve = AsyncMock()
        context = _DialPromptSkillsContext()
        initializer = _DialPromptSkillInitializer(
            config_provider=_make_config_provider(skills=None),
            resolver=resolver,
            context=context,
        )

        assert await initializer.initialize() == []

        resolver.resolve.assert_not_awaited()
        assert context.resolved_skills == []

    @pytest.mark.asyncio
    async def test_empty_skills_is_noop(self):
        resolver = MagicMock()
        resolver.resolve = AsyncMock()
        context = _DialPromptSkillsContext()
        initializer = _DialPromptSkillInitializer(
            config_provider=_make_config_provider(skills=[]),
            resolver=resolver,
            context=context,
        )

        await initializer.initialize()

        resolver.resolve.assert_not_awaited()

    @pytest.mark.asyncio
    async def test_happy_path_populates_context(self):
        configs = [DialPromptSkillConfig(url="prompts/b/s1")]
        resolver = MagicMock()
        resolver.resolve = AsyncMock(
            return_value=SkillResolution(
                resolved=[_resolved("prompts/b/s1", "s1")],
                issues=[],
            )
        )
        context = _DialPromptSkillsContext()
        initializer = _DialPromptSkillInitializer(
            config_provider=_make_config_provider(skills=configs),
            resolver=resolver,
            context=context,
        )

        assert await initializer.initialize() == []

        resolver.resolve.assert_awaited_once_with(configs)
        assert len(context.resolved_skills) == 1
        assert context.resolved_skills[0].metadata.name == "s1"

    @pytest.mark.asyncio
    async def test_per_url_failures_flow_to_context(self):
        configs = [DialPromptSkillConfig(url="prompts/b/broken")]
        resolver = MagicMock()
        resolver.resolve = AsyncMock(
            return_value=SkillResolution(
                resolved=[],
                issues=[SkillIssue(url="prompts/b/broken", reason="fetch failed")],
            )
        )
        context = _DialPromptSkillsContext()
        initializer = _DialPromptSkillInitializer(
            config_provider=_make_config_provider(skills=configs),
            resolver=resolver,
            context=context,
        )

        [issue] = await initializer.initialize()

        assert issue.kind is None
        assert issue.level == InitializationIssueLevel.ERROR
        assert issue.subject == "prompts/b/broken"

    @pytest.mark.asyncio
    async def test_resolver_exception_becomes_catastrophic(self):
        configs = [DialPromptSkillConfig(url="prompts/b/s1")]
        resolver = MagicMock()
        resolver.resolve = AsyncMock(side_effect=RuntimeError("DIAL Core is down"))
        context = _DialPromptSkillsContext()
        initializer = _DialPromptSkillInitializer(
            config_provider=_make_config_provider(skills=configs),
            resolver=resolver,
            context=context,
        )

        [issue] = await initializer.initialize()

        assert context.resolved_skills == []
        assert issue.kind == SkillIssueKind.CATASTROPHIC
        assert issue.level == InitializationIssueLevel.CRITICAL
        assert "DIAL Core is down" in issue.message
