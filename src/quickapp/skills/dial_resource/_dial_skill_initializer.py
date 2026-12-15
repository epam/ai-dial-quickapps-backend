import logging

from injector import ProviderOf, inject

from quickapp.common.base_initializer import CompletionInitializer
from quickapp.common.initialization_issue import InitializationIssue
from quickapp.config.application import ApplicationConfig
from quickapp.config.skill import DialSkillConfig
from quickapp.skills.dial_resource._dial_skills_context import _DialSkillsContext
from quickapp.skills.skill_resolver import DialSkillResourceResolver

logger = logging.getLogger(__name__)


@inject
class _DialSkillInitializer(CompletionInitializer):
    """Eagerly resolves DIAL skill resources during the initialization phase so
    the merged skill set is available to ``_AddSystemPromptTransformer``.

    The direct analogue of ``_DialPromptSkillInitializer``: reads
    ``ApplicationConfig.skills`` via ``ProviderOf``, delegates to
    the resolver, and pushes the output into ``_DialSkillsContext``.
    """

    def __init__(
        self,
        config_provider: ProviderOf[ApplicationConfig],
        resolver: DialSkillResourceResolver,
        context: _DialSkillsContext,
    ) -> None:
        self._config_provider = config_provider
        self._resolver = resolver
        self._context = context

    async def initialize(self) -> list[InitializationIssue]:
        await self.__initialize()
        return self._context.issues

    async def __initialize(self) -> None:
        skill_configs = self._config_provider.get().skills or []
        dial_skill_configs = [cfg for cfg in skill_configs if isinstance(cfg, DialSkillConfig)]
        if not dial_skill_configs:
            return

        try:
            output = await self._resolver.resolve(dial_skill_configs)
        except Exception as exc:
            logger.exception("DIAL skill resolution failed")
            self._context.extend_issues(
                [InitializationIssue.skill_catastrophic(f"Failed to resolve DIAL skills: {exc}")]
            )
            return

        self._context.extend_resolved_skills(output.resolved)
        self._context.extend_issues([issue.to_issue() for issue in output.issues])
