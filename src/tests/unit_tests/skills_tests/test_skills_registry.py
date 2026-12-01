from unittest.mock import MagicMock

import pytest

from quickapp.common.initialization_issue import InitializationIssue, IssueCategory
from quickapp.skills.dial_prompt import _DialPromptSkillsContext
from quickapp.skills.registry._skills_registry import SkillsRegistry
from quickapp.skills.registry._skills_registry_initializer import _SkillsRegistryInitializer
from quickapp.skills.registry.agent_skills_provider import AgentSkillsProvider
from quickapp.skills.skill_metadata import SkillMetadata
from tests.unit_tests.common.common import make_resolved_skill as _resolved


def _predefined_provider(
    skills: list[SkillMetadata] | None = None,
    contents: dict[str, str] | None = None,
) -> MagicMock:
    skills = skills or []
    contents = contents or {}
    provider = MagicMock(spec=AgentSkillsProvider)
    provider.order = AgentSkillsProvider.order
    provider.display_name = AgentSkillsProvider.display_name
    provider.resolved_skills = [
        _resolved(f"predefined:{m.name}", m.name, m.description, contents[m.name]) for m in skills
    ]
    return provider


def _skill(name: str, description: str = "A skill") -> SkillMetadata:
    return SkillMetadata(name=name, description=description)


class TestSkillsRegistryNoContext:
    """Preview off: no dial-prompt provider is contributed."""

    @pytest.mark.asyncio
    async def test_returns_predefined_only(self):
        predefined = [_skill("predefined-skill")]
        contents = {"predefined-skill": "# Predefined\nContent here"}
        registry = SkillsRegistry(providers=[_predefined_provider(predefined, contents)])

        xml = await registry.get_prompt_part()

        assert "predefined-skill" in xml
        assert "<available_skills>" in xml

    def test_get_skill_content_returns_predefined(self):
        contents = {"my-skill": "# My Skill\nContent"}
        registry = SkillsRegistry(providers=[_predefined_provider([_skill("my-skill")], contents)])

        assert registry.get_skill_content("my-skill") == "# My Skill\nContent"

    def test_get_skill_content_unknown_raises(self):
        registry = SkillsRegistry(providers=[_predefined_provider()])

        with pytest.raises(FileNotFoundError, match="Skill not found"):
            registry.get_skill_content("nonexistent")

    @pytest.mark.asyncio
    async def test_empty_predefined_returns_empty_xml(self):
        registry = SkillsRegistry(providers=[_predefined_provider()])

        assert await registry.get_prompt_part() == ""


class TestSkillsRegistryWithContext:
    """Preview on: a dial-prompt provider is contributed and pre-populated."""

    @pytest.mark.asyncio
    async def test_merges_predefined_and_context_skills(self):
        predefined = [_skill("predefined")]
        contents = {"predefined": "Predefined content"}

        context = _DialPromptSkillsContext()
        context.extend_resolved_skills(
            [_resolved("prompts/b/dial-skill", "dial-skill", "From DIAL", "DIAL skill content")]
        )

        registry = SkillsRegistry(providers=[_predefined_provider(predefined, contents), context])

        xml = await registry.get_prompt_part()

        assert "predefined" in xml
        assert "dial-skill" in xml

    @pytest.mark.asyncio
    async def test_predefined_wins_on_name_collision_and_records_issue(self):
        predefined = [_skill("shared-name", "Predefined version")]
        contents = {"shared-name": "Predefined content"}

        context = _DialPromptSkillsContext()
        context.extend_resolved_skills(
            [_resolved("prompts/b/collides", "shared-name", "DIAL version", "DIAL content")]
        )

        registry = SkillsRegistry(providers=[_predefined_provider(predefined, contents), context])

        xml = await registry.get_prompt_part()
        assert "Predefined version" in xml
        assert registry.get_skill_content("shared-name") == "Predefined content"

        [collision] = registry.collision_issues()
        assert collision.category == IssueCategory.SKILLS
        assert collision.subject == "prompts/b/collides"
        assert "already provided by predefined skills" in collision.message

    @pytest.mark.asyncio
    async def test_get_skill_content_for_context_skill(self):
        context = _DialPromptSkillsContext()
        context.extend_resolved_skills(
            [_resolved("prompts/b/only", "dial-only", content="DIAL prompt skill content")]
        )

        registry = SkillsRegistry(providers=[_predefined_provider(), context])

        assert registry.get_skill_content("dial-only") == "DIAL prompt skill content"

    @pytest.mark.asyncio
    async def test_merge_caches_result(self):
        """Repeated calls must not re-run the merge (and so must not re-record
        collision warnings)."""
        predefined = [_skill("shared")]
        contents = {"shared": "Predefined content"}

        context = _DialPromptSkillsContext()
        context.extend_resolved_skills(
            [_resolved("prompts/b/collides", "shared", "DIAL version", "DIAL content")]
        )

        registry = SkillsRegistry(providers=[_predefined_provider(predefined, contents), context])

        await registry.get_prompt_part()
        await registry.get_prompt_part()
        registry.get_skill_content("shared")

        assert len(registry.collision_issues()) == 1

    @pytest.mark.asyncio
    async def test_context_issues_preserved_through_merge(self):
        """Pre-existing per-URL issues in the context are not lost by
        the registry's merge."""
        context = _DialPromptSkillsContext()
        context.extend_issues([InitializationIssue.skill("Fetch failed", url="prompts/b/broken")])

        registry = SkillsRegistry(providers=[_predefined_provider(), context])

        await registry.get_prompt_part()
        assert [i.subject for i in context.issues] == ["prompts/b/broken"]

    @pytest.mark.asyncio
    async def test_registry_initializer_reports_collisions(self):
        predefined = [_skill("shared")]
        context = _DialPromptSkillsContext()
        context.extend_resolved_skills([_resolved("prompts/b/collides", "shared")])
        registry = SkillsRegistry(
            providers=[_predefined_provider(predefined, {"shared": "c"}), context]
        )

        issues = await _SkillsRegistryInitializer(registry).initialize()

        assert [i.subject for i in issues] == ["prompts/b/collides"]
