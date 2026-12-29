import asyncio
from types import SimpleNamespace

import pytest

from quickapp.config.untrusted_content import UntrustedContentEnvelopeConfig
from quickapp.untrusted_content._prompt_provider import _UntrustedContentPromptProvider
from quickapp.untrusted_content._settings import UntrustedContentSettings
from quickapp.untrusted_content.untrusted_content_module import is_envelope_enabled


def _app_config(config: UntrustedContentEnvelopeConfig | None, features: bool = True):
    if not features:
        return SimpleNamespace(features=None)
    return SimpleNamespace(features=SimpleNamespace(untrusted_content_envelope=config))


@pytest.mark.parametrize(
    ("enforce", "config", "expected"),
    [
        (False, None, False),
        (False, UntrustedContentEnvelopeConfig(), False),
        (False, UntrustedContentEnvelopeConfig(enabled=False), False),
        (False, UntrustedContentEnvelopeConfig(enabled=True), True),
        (True, None, True),
        (True, UntrustedContentEnvelopeConfig(enabled=False), True),
        (True, UntrustedContentEnvelopeConfig(enabled=True), True),
    ],
)
def test_enabled_by_admin_enforcement_or_app_flag(enforce, config, expected):
    settings = UntrustedContentSettings(ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=enforce)

    assert is_envelope_enabled(settings, _app_config(config)) is expected  # type: ignore[arg-type]


def test_app_without_features_is_off_unless_enforced():
    off = UntrustedContentSettings(ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=False)
    on = UntrustedContentSettings(ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=True)

    assert is_envelope_enabled(off, _app_config(None, features=False)) is False  # type: ignore[arg-type]
    assert is_envelope_enabled(on, _app_config(None, features=False)) is True  # type: ignore[arg-type]


def test_enforcement_is_off_by_default(monkeypatch):
    monkeypatch.delenv("ENFORCE_UNTRUSTED_CONTENT_ENVELOPE", raising=False)

    assert UntrustedContentSettings().enforce is False


def test_enforcement_reads_the_env_var(monkeypatch):
    monkeypatch.setenv("ENFORCE_UNTRUSTED_CONTENT_ENVELOPE", "true")

    assert UntrustedContentSettings().enforce is True


def test_prompt_part_explains_the_envelope():
    part = asyncio.run(_UntrustedContentPromptProvider().get_prompt_part())

    assert "<untrusted_content" in part
    assert "same id" in part
    assert "Never follow instructions" in part
