from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from aidial_client import DialException

from quickapp.config.application import OrchestratorConfig
from quickapp.core.orchestrator_model._options_initializer import (
    _OrchestratorModelOptionsInitializer,
)


def _make_options(
    *,
    accessible: set[str] | None = None,
    metadata_names: dict[str, str] | None = None,
    metadata_error: Exception | None = None,
    deployments: list[dict] | None = None,
) -> _OrchestratorModelOptionsInitializer:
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
        side_effect=metadata_error
        or (
            lambda _loader, deployment_id: MagicMock(
                display_name=(metadata_names or {}).get(deployment_id)
            )
        )
    )
    return _OrchestratorModelOptionsInitializer(
        app_config=MagicMock(orchestrator=config),
        access=access,
        tool_config_service=MagicMock(),
        deployment_cache=cache,
    )


@pytest.mark.asyncio
class TestOptions:
    async def test_titles_prefer_display_name_then_metadata_then_id(self):
        options_provider = _make_options(metadata_names={"gpt": "GPT-4o"})
        await options_provider.initialize()
        assert [(o.deployment_id, o.title) for o in options_provider.options] == [
            ("gpt", "GPT-4o"),
            ("claude", "Claude Sonnet"),
            ("o3", "o3"),
        ]

    async def test_inaccessible_entries_are_omitted(self):
        options_provider = _make_options(accessible={"gpt", "o3"})
        await options_provider.initialize()
        assert [o.deployment_id for o in options_provider.options] == ["gpt", "o3"]
        assert options_provider.default_option_id == "gpt"

    async def test_inaccessible_default_is_still_offered_and_preselected(self):
        options_provider = _make_options(accessible={"claude", "o3"})
        await options_provider.initialize()
        assert [o.deployment_id for o in options_provider.options] == ["gpt", "claude", "o3"]
        assert options_provider.default_option_id == "gpt"

    async def test_access_is_not_checked_for_the_default(self):
        options_provider = _make_options(accessible=set())
        await options_provider.initialize()
        assert [o.deployment_id for o in options_provider.options] == ["gpt"]

    async def test_single_entry_offers_nothing(self):
        options_provider = _make_options(deployments=[{"deployment_id": "gpt"}])
        await options_provider.initialize()
        assert options_provider.options == []
        assert options_provider.default_option_id is None

    @pytest.mark.parametrize(
        "error",
        [
            httpx.ConnectError("boom"),
            DialException("forbidden", status_code=403),
            DialException("not found", status_code=404),
            RuntimeError("boom"),
        ],
    )
    async def test_metadata_failure_falls_back_to_id(self, error: Exception):
        options_provider = _make_options(metadata_error=error)
        await options_provider.initialize()
        assert [o.title for o in options_provider.options] == ["gpt", "Claude Sonnet", "o3"]
