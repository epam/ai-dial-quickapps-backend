"""Keeps the app under test independent of a developer's local ``.env``.

A local ``.env`` reaches the test process in three ways: the Makefile (``-include .env`` +
``export``), pytest-env (``env_files`` in pyproject.toml) and the shell. CI has none of them, so
an app setting there (e.g. ``SHOW_USAGE_STATISTICS=true``) would make a local replay differ from CI
and end up in a recording. A component test sets what its case needs in the test itself.
"""

import os
from collections.abc import Iterable

import pytest
from pydantic_settings import BaseSettings

import quickapp.app_factory  # noqa: F401  (imports every module, so every settings class exists)

RECORDING_ENV = frozenset({"DIAL_URL", "DIAL_API_KEY"})
"""The only settings a recording takes from the environment: the DIAL Core to record against."""


def app_setting_env_names() -> set[str]:
    """Lower-cased env names of every pydantic-settings field in the app."""
    names: set[str] = set()
    pending = list(BaseSettings.__subclasses__())
    while pending:
        settings = pending.pop()
        pending.extend(settings.__subclasses__())
        if not settings.__module__.startswith("quickapp."):
            continue
        prefix = settings.model_config.get("env_prefix", "")
        for name, field in settings.model_fields.items():
            alias = (
                field.validation_alias if isinstance(field.validation_alias, str) else field.alias
            )
            names.add((alias or f"{prefix}{name}").lower())
    return names


def isolate_from_local_env(monkeypatch: pytest.MonkeyPatch, keep: Iterable[str] = ()) -> None:
    """Remove every app setting (and its nested ``NAME__…`` variables) from the environment."""
    names = app_setting_env_names() - {name.lower() for name in keep}
    for env_name in list(os.environ):
        lowered = env_name.lower()
        if lowered in names or any(lowered.startswith(f"{name}__") for name in names):
            monkeypatch.delenv(env_name)


def case_env(node: pytest.Item) -> dict[str, str]:
    """App settings a case asks for with ``@pytest.mark.app_env(NAME="value")``.

    Markers on the module, class and test merge; the closest one wins. A name that is not an app
    setting fails, so a typo can't be silently ignored.
    """
    env: dict[str, str] = {}
    for marker in reversed(list(node.iter_markers("app_env"))):  # farthest first
        env.update({name: str(value) for name, value in marker.kwargs.items()})
    unknown = sorted(name for name in env if name.lower() not in app_setting_env_names())
    assert not unknown, f"app_env: not an app setting: {unknown}"
    return env
