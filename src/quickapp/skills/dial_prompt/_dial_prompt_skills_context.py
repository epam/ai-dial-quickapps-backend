import threading

from quickapp.common.initialization_issue import InitializationIssue
from quickapp.skills.skills_provider import ResolvedSkill, SkillsProvider


class _DialPromptSkillsContext(SkillsProvider):
    """Request-scoped bag of state populated by ``_DialPromptSkillInitializer``
    and the ``SkillsProvider`` ``SkillsRegistry`` consumes for it.

    Mirrors ``_MCPToolingContext`` in spirit but is a standalone class — the
    ``ToolingContextBase._tools`` field name does not fit the skills domain.
    Prompt skills are single-document, so their skills carry no ``reader``.
    """

    order = 10
    display_name = "DIAL prompt skills"

    def __init__(self) -> None:
        self._resolved_skills: list[ResolvedSkill] = []
        self._issues: list[InitializationIssue] = []
        self._lock = threading.Lock()

    @property
    def resolved_skills(self) -> list[ResolvedSkill]:
        return self._resolved_skills

    @property
    def issues(self) -> list[InitializationIssue]:
        return list(self._issues)

    def extend_resolved_skills(self, skills: list[ResolvedSkill]) -> None:
        with self._lock:
            self._resolved_skills.extend(skills)

    def extend_issues(self, issues: list[InitializationIssue]) -> None:
        with self._lock:
            self._issues.extend(issues)
