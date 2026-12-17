import httpx
import pytest

from quickapp.dial_core_services._consent_refusal import consent_required_application

_APP = "applications/bucket/app"


def _response(
    status: int, body: object | None = None, content: bytes | None = None
) -> httpx.Response:
    if content is not None:
        return httpx.Response(status, content=content)
    return httpx.Response(status, json=body)


def _consent_body(applications: object) -> dict:
    return {
        "error": {
            "message": "Consent required",
            "code": "resource_consent_required",
            "applications": applications,
        }
    }


def test_consent_refusal_returns_the_first_application():
    response = _response(403, _consent_body([_APP, "applications/bucket/other"]))
    assert consent_required_application(response) == _APP


@pytest.mark.parametrize(
    "response",
    [
        pytest.param(_response(403, {"error": {"message": "Forbidden"}}), id="plain-403"),
        pytest.param(_response(401, _consent_body([_APP])), id="non-403-with-code"),
        pytest.param(_response(404, _consent_body([_APP])), id="404-with-code"),
        pytest.param(_response(403, content=b"not json"), id="malformed-body"),
        pytest.param(_response(403, content=b""), id="empty-body"),
        pytest.param(_response(403, {"message": "no error key"}), id="no-error-key"),
        pytest.param(_response(403, {"error": "a string"}), id="error-not-object"),
        pytest.param(_response(403, ["a", "list"]), id="body-is-list"),
        pytest.param(_response(403, _consent_body([])), id="empty-applications"),
        pytest.param(_response(403, _consent_body(None)), id="null-applications"),
        pytest.param(_response(403, _consent_body(_APP)), id="applications-not-list"),
        pytest.param(_response(403, _consent_body([42])), id="non-string-entry"),
        pytest.param(_response(403, _consent_body([""])), id="empty-string-entry"),
    ],
)
def test_not_a_consent_case(response: httpx.Response):
    assert consent_required_application(response) is None


def test_unread_streamed_body_is_not_a_consent_case():
    async def _body():
        yield b'{"error": {"code": "resource_consent_required", "applications": ["a"]}}'

    response = httpx.Response(403, content=_body())
    assert consent_required_application(response) is None
