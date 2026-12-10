import logging

import pytest
from pydantic import ValidationError

import quickapp.common  # noqa: F401  # isort: skip -- must load before config.application
from quickapp.config import application  # isort: skip
from quickapp.config.application import OrchestratorConfig  # isort: skip


def _entry(deployment_id: str, **extra) -> dict:
    return {"deployment_id": deployment_id, **extra}


@pytest.fixture(autouse=True)
def _no_env_default(monkeypatch):
    monkeypatch.delenv("DEFAULT_ORCHESTRATOR_DEPLOYMENT_ID", raising=False)


class TestValidList:
    def test_default_is_selected(self):
        config = OrchestratorConfig.model_validate(
            {"deployments": [_entry("a"), _entry("b", default=True)]}
        )
        assert config.default_deployment.deployment_id == "b"

    def test_single_entry_may_omit_default(self):
        config = OrchestratorConfig.model_validate({"deployments": [_entry("a")]})
        assert config.default_deployment.deployment_id == "a"

    def test_parameters_stay_on_their_entry(self):
        config = OrchestratorConfig.model_validate(
            {
                "deployments": [
                    _entry("a", default=True, parameters={"temperature": 0.2}),
                    _entry("b", parameters={"max_tokens": 10}),
                ]
            }
        )
        first, second = config.deployments
        assert (first.parameters.temperature, first.parameters.max_tokens) == (0.2, None)
        assert (second.parameters.temperature, second.parameters.max_tokens) == (None, 10)


class TestLegacyDeployment:
    def test_is_normalized_to_default_single_entry(self, caplog, monkeypatch):
        monkeypatch.setattr(application, "_legacy_deployment_warned", False)
        with caplog.at_level(logging.WARNING):
            config = OrchestratorConfig.model_validate(
                {"deployment": _entry("legacy", parameters={"temperature": 0.5})}
            )
        assert [d.deployment_id for d in config.deployments] == ["legacy"]
        assert config.default_deployment.default is True
        assert config.default_deployment.parameters.temperature == 0.5
        assert config.deployment is None
        assert "deprecated" in caplog.text

    def test_deprecation_is_warned_once_per_process(self, caplog, monkeypatch):
        monkeypatch.setattr(application, "_legacy_deployment_warned", False)
        with caplog.at_level(logging.WARNING):
            for _ in range(3):
                OrchestratorConfig.model_validate({"deployment": _entry("legacy")})
        assert caplog.text.count("deprecated") == 1

    def test_normalized_config_revalidates(self):
        config = OrchestratorConfig.model_validate({"deployment": _entry("legacy")})
        again = OrchestratorConfig.model_validate(config.model_dump(exclude_none=True))
        assert again.default_deployment.deployment_id == "legacy"

    def test_legacy_name_alias_still_works(self):
        config = OrchestratorConfig.model_validate({"deployment": {"name": "legacy"}})
        assert config.default_deployment.deployment_id == "legacy"


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"deployments": [_entry("a"), _entry("b")]}, "No default deployment"),
        (
            {"deployments": [_entry("a", default=True), _entry("b", default=True)]},
            "More than one default deployment",
        ),
        (
            {"deployments": [_entry("a", default=True), _entry("a")]},
            "Duplicate deployment id 'a'",
        ),
        (
            {
                "deployments": [
                    _entry("a", default=True, display_name="X"),
                    _entry("b", display_name="X"),
                ]
            },
            "Duplicate display name 'X'",
        ),
        ({"deployment": _entry("a"), "deployments": [_entry("a")]}, "Ambiguous"),
        ({"deployments": []}, "Empty deployments list"),
        ({}, "not configured"),
    ],
)
def test_invalid_manifests_are_rejected(payload, message):
    with pytest.raises(ValidationError, match=message):
        OrchestratorConfig.model_validate(payload)
