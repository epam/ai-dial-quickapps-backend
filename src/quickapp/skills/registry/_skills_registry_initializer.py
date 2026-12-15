from injector import inject

from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.initialization_issue import InitializationIssue
from quickapp.skills.registry._skills_registry import SkillsRegistry


@inject
class _SkillsRegistryInitializer(CompletionInitializer):
    """Merges the skill sources once they are resolved and reports name collisions."""

    # After every skill source initializer (order 0).
    order = 100

    def __init__(self, registry: SkillsRegistry) -> None:
        self._registry = registry

    async def initialize(self) -> list[InitializationIssue]:
        return self._registry.collision_issues()
