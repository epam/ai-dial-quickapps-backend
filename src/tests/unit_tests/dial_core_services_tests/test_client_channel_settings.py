import pytest

from quickapp.dial_core_services._client_channel_settings import ClientChannelSettings

_NEW_ENV = "DIAL_CLIENT_CHANNEL_TIMEOUT_SECONDS"
_OLD_ENV = "DIAL_INTERACTIVE_LOGIN_TIMEOUT_SECONDS"


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch):
    monkeypatch.delenv(_NEW_ENV, raising=False)
    monkeypatch.delenv(_OLD_ENV, raising=False)


def test_default_timeout():
    assert ClientChannelSettings().client_channel_timeout_seconds == 120.0


def test_new_env_variable(monkeypatch):
    monkeypatch.setenv(_NEW_ENV, "7")
    assert ClientChannelSettings().client_channel_timeout_seconds == 7.0


def test_deprecated_env_variable_is_still_read(monkeypatch):
    monkeypatch.setenv(_OLD_ENV, "9")
    assert ClientChannelSettings().client_channel_timeout_seconds == 9.0


def test_new_env_variable_wins_when_both_set(monkeypatch):
    monkeypatch.setenv(_NEW_ENV, "7")
    monkeypatch.setenv(_OLD_ENV, "9")
    assert ClientChannelSettings().client_channel_timeout_seconds == 7.0


def test_constructor_accepts_field_name():
    assert (
        ClientChannelSettings(client_channel_timeout_seconds=3).client_channel_timeout_seconds
        == 3.0
    )
