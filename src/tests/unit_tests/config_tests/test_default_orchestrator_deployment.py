import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

from quickapp.config.agent_settings import AgentSettings
from quickapp.config.application import OrchestratorConfig

_ENV_VAR = "DEFAULT_ORCHESTRATOR_DEPLOYMENT_ID"
_SAMPLE_DEPLOYMENT = "gpt-4o-2024-05-13"
_REPO_ROOT = Path(__file__).resolve().parents[4]
_SRC_PATH = _REPO_ROOT / "src"


class TestAgentSettingsDefaultDeploymentId:
    def test_loads_via_alias(self, monkeypatch):
        monkeypatch.setenv(_ENV_VAR, _SAMPLE_DEPLOYMENT)
        assert AgentSettings().default_orchestrator_deployment_id == _SAMPLE_DEPLOYMENT

    def test_unset_is_none(self, monkeypatch):
        monkeypatch.delenv(_ENV_VAR, raising=False)
        assert AgentSettings().default_orchestrator_deployment_id is None

    def test_blank_value_is_none(self, monkeypatch):
        monkeypatch.setenv(_ENV_VAR, "   ")
        assert AgentSettings().default_orchestrator_deployment_id is None

    def test_value_is_stripped(self, monkeypatch):
        monkeypatch.setenv(_ENV_VAR, "  gpt-4o  ")
        assert AgentSettings().default_orchestrator_deployment_id == "gpt-4o"


class TestEnvDefaultNormalization:
    def test_env_unset_and_nothing_configured_is_rejected(self, monkeypatch):
        monkeypatch.delenv(_ENV_VAR, raising=False)
        with pytest.raises(ValueError, match="not configured"):
            OrchestratorConfig()

    def test_env_set_feeds_single_default_entry(self, monkeypatch):
        monkeypatch.setenv(_ENV_VAR, _SAMPLE_DEPLOYMENT)
        config = OrchestratorConfig()
        assert [d.deployment_id for d in config.deployments] == [_SAMPLE_DEPLOYMENT]
        assert config.default_deployment.deployment_id == _SAMPLE_DEPLOYMENT

    def test_manifest_deployments_win_over_env(self, monkeypatch):
        monkeypatch.setenv(_ENV_VAR, _SAMPLE_DEPLOYMENT)
        config = OrchestratorConfig.model_validate({"deployments": [{"deployment_id": "other"}]})
        assert config.default_deployment.deployment_id == "other"


def _dump_schema_in_subprocess(env: dict[str, str]) -> dict:
    """Run a fresh Python interpreter to dump ApplicationConfig.model_json_schema().

    Module-level evaluation of OrchestratorConfig.deployment freezes the env-driven
    default at import time, so the only reliable way to assert "schema under env X"
    is a fresh process.
    """
    # `quickapp.common` is imported before `quickapp.config.application` to load the
    # common package init first — `application.py` and `quickapp.common.staged_base_tool`
    # form a circular import that resolves only when common's __init__ has fully run.
    script = textwrap.dedent("""
        import json
        import sys

        sys.path.insert(0, sys.argv[1])

        import quickapp.common  # noqa: F401  -- order-sensitive
        from quickapp.config.application import ApplicationConfig

        json.dump(ApplicationConfig.model_json_schema(include_dial_fields=False), sys.stdout)
        """)
    proc = subprocess.run(
        [sys.executable, "-c", script, str(_SRC_PATH)],
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _baseline_env() -> dict[str, str]:
    env = os.environ.copy()
    env.pop(_ENV_VAR, None)
    return env


@pytest.fixture(scope="module")
def baseline_schema() -> dict:
    return _dump_schema_in_subprocess(_baseline_env())


@pytest.fixture(scope="module")
def with_default_schema() -> dict:
    env = _baseline_env()
    env[_ENV_VAR] = _SAMPLE_DEPLOYMENT
    return _dump_schema_in_subprocess(env)


class TestSchemaReflectsEnvDefault:
    def test_neither_field_is_required_in_schema(self, baseline_schema):
        orchestrator = baseline_schema["properties"]["orchestrator"]
        assert "default" not in orchestrator["properties"]["deployments"].get("default", {})
        assert "deployment" not in orchestrator.get("required", [])
        assert "deployments" not in orchestrator.get("required", [])

    def test_env_set_injects_default_into_deployments(self, with_default_schema):
        deployments = with_default_schema["properties"]["orchestrator"]["properties"]["deployments"]
        assert deployments["default"] == [{"deployment_id": _SAMPLE_DEPLOYMENT, "default": True}]

    def test_env_set_does_not_mutate_dial_deployment_config_def(
        self, baseline_schema, with_default_schema
    ):
        # The shared $def must stay identical — only the referencing slot gains a default.
        assert (
            baseline_schema["$defs"]["OrchestratorDeploymentConfig"]
            == with_default_schema["$defs"]["OrchestratorDeploymentConfig"]
        )

    def test_env_blank_behaves_like_unset(self):
        env = _baseline_env()
        env[_ENV_VAR] = "   "
        schema = _dump_schema_in_subprocess(env)
        deployments = schema["properties"]["orchestrator"]["properties"]["deployments"]
        assert deployments.get("default") in (None, [])
