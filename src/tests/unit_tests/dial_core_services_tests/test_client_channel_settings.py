import logging

import pytest

from quickapp.dial_core_services._client_channel_settings import ClientChannelSettings

_NEW_ENV = "DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS"
_OLD_ENV = "DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS"
_LOGGER = "quickapp.dial_core_services._client_channel_settings"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(_NEW_ENV, raising=False)
    monkeypatch.delenv(_OLD_ENV, raising=False)


def _deprecation_warnings(caplog) -> list[logging.LogRecord]:
    return [
        r
        for r in caplog.records
        if r.name == _LOGGER and r.levelno == logging.WARNING and _OLD_ENV in r.getMessage()
    ]


def test_default_timeout(caplog):
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ClientChannelSettings().client_channel_timeout_seconds == 120.0
    assert _deprecation_warnings(caplog) == []


def test_new_env_variable(monkeypatch, caplog):
    monkeypatch.setenv(_NEW_ENV, "7")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ClientChannelSettings().client_channel_timeout_seconds == 7.0
    assert _deprecation_warnings(caplog) == []


def test_deprecated_env_variable_is_still_read_with_a_warning(monkeypatch, caplog):
    monkeypatch.setenv(_OLD_ENV, "9")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ClientChannelSettings().client_channel_timeout_seconds == 9.0
    assert len(_deprecation_warnings(caplog)) == 1


def test_new_env_variable_wins_when_both_set(monkeypatch, caplog):
    monkeypatch.setenv(_NEW_ENV, "7")
    monkeypatch.setenv(_OLD_ENV, "9")
    with caplog.at_level(logging.WARNING, logger=_LOGGER):
        assert ClientChannelSettings().client_channel_timeout_seconds == 7.0
    assert len(_deprecation_warnings(caplog)) == 1


def test_constructor_accepts_field_name():
    assert (
        ClientChannelSettings(client_channel_timeout_seconds=3).client_channel_timeout_seconds
        == 3.0
    )
