from unittest.mock import AsyncMock, MagicMock

import pytest
from aidial_sdk.exceptions import InvalidRequestError

from quickapp.config.application import OrchestratorConfig
from quickapp.core.agent.orchestrator_model_resolver import OrchestratorModelResolver


def _make_resolver(
    *,
    pick: str | None = None,
    accessible: set[str] | None = None,
    metadata_names: dict[str, str] | None = None,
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
    cache = MagicMock()
    cache.fetch_metadata = AsyncMock(
        side_effect=lambda _loader, deployment_id: MagicMock(
            display_name=(metadata_names or {}).get(deployment_id)
        )
    )
    return OrchestratorModelResolver(
        app_config=MagicMock(orchestrator=config),
        pick=pick,
        access=access,
        tool_config_service=MagicMock(),
        deployment_cache=cache,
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


@pytest.mark.asyncio
class TestOptions:
    async def test_titles_prefer_display_name_then_metadata_then_id(self):
        resolver = _make_resolver(metadata_names={"gpt": "GPT-4o"})
        await resolver.initialize()
        assert [(o.deployment_id, o.title) for o in resolver.options] == [
            ("gpt", "GPT-4o"),
            ("claude", "Claude Sonnet"),
            ("o3", "o3"),
        ]

    async def test_inaccessible_entries_are_omitted(self):
        resolver = _make_resolver(accessible={"gpt", "o3"})
        await resolver.initialize()
        assert [o.deployment_id for o in resolver.options] == ["gpt", "o3"]
        assert resolver.default_option_id == "gpt"

    async def test_default_falls_back_to_first_accessible(self):
        resolver = _make_resolver(accessible={"claude", "o3"})
        await resolver.initialize()
        assert resolver.default_option_id == "claude"

    async def test_single_entry_offers_nothing(self):
        resolver = _make_resolver(deployments=[{"deployment_id": "gpt"}])
        await resolver.initialize()
        assert resolver.options == []
        assert resolver.default_option_id is None

    async def test_metadata_failure_falls_back_to_id(self):
        resolver = _make_resolver()
        resolver._OrchestratorModelResolver__deployment_cache.fetch_metadata = AsyncMock(
            side_effect=RuntimeError("boom")
        )  # noqa: SLF001
        await resolver.initialize()
        assert [o.title for o in resolver.options] == ["gpt", "Claude Sonnet", "o3"]
