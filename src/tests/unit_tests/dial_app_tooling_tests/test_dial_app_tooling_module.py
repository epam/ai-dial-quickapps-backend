from unittest.mock import MagicMock

import pytest

from quickapp.common.initialization_issue import IssueCategory
from quickapp.config.toolsets.dial_app import DialAppToolSet
from quickapp.dial_app_tooling.dial_app_tooling_module import DialAppToolingModule

from ._helpers import make_resolver


def test_provide_initializers_returns_resolver():
    module = DialAppToolingModule()
    resolver_instance = MagicMock()
    provider = MagicMock()
    provider.get.return_value = resolver_instance

    result = module._DialAppToolingModule__provide_initializers(provider)  # type: ignore[attr-defined]

    assert result == [resolver_instance]
    provider.get.assert_called_once()


@pytest.mark.asyncio
async def test_initialize_returns_resolver_issues():
    """Resolver-captured failures reach the Initialization issues stage through the
    value initialize() returns."""
    toolset = DialAppToolSet(name="my-app", deployment_id="dep")
    resolver, _, _, _ = make_resolver(toolsets=[toolset], metadata=RuntimeError("boom"))

    issues = await resolver.initialize()

    assert [(i.category, i.subject) for i in issues] == [(IssueCategory.TOOLS, "my-app")]
