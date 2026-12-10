from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_sdk.exceptions import InvalidRequestError

from quickapp.config.application import OrchestratorConfig
from quickapp.core.agent.orchestrator_model_resolver import OrchestratorModelResolver


def _make_resolver(
    *,
    pick: str | None = None,
    accessible: set[str] | None = None,
    deployments: list[dict] | None = None,
) -> OrchestratorModelResolver:
    config = OrchestratorConfig.model_validate(
        {
            "deployments": deployments
            or [
                {"deployment_id": "gpt", "default": True},
                {"deployment_id": "claude", "display_name": "Claude Sonnet"},
                {"deployment_id": "o3"},
            ]
        }
    )
    access = MagicMock()
    access.is_accessible = AsyncMock(side_effect=lambda i: accessible is None or i in accessible)
    return OrchestratorModelResolver(
        app_config=MagicMock(orchestrator=config),
        pick=pick,
        access=access,
    )


class TestDeployment:
    def test_no_pick_uses_default(self):
        assert _make_resolver().deployment.deployment_id == "gpt"

    def test_known_pick_selects_its_entry(self):
        assert _make_resolver(pick="claude").deployment.deployment_id == "claude"

    def test_unknown_pick_is_rejected_naming_only_the_value(self):
        with pytest.raises(InvalidRequestError) as error:
            _ = _make_resolver(pick="llama").deployment
        assert "llama" in error.value.message
        assert "claude" not in error.value.message


@pytest.mark.asyncio
class TestVerifyAccess:
    async def test_inaccessible_pick_is_rejected(self):
        resolver = _make_resolver(pick="claude", accessible={"gpt"})
        with pytest.raises(InvalidRequestError, match="claude"):
            await resolver.verify_access()

    async def test_accessible_pick_passes(self):
        await _make_resolver(pick="claude", accessible={"claude"}).verify_access()

    async def test_default_and_missing_pick_skip_the_check(self):
        for pick in (None, "gpt"):
            resolver = _make_resolver(pick=pick, accessible=set())
            await resolver.verify_access()
            resolver_access = resolver._OrchestratorModelResolver__access  # noqa: SLF001
            resolver_access.is_accessible.assert_not_awaited()
