from http import HTTPStatus

import httpx

_CONSENT_REQUIRED_CODE = "resource_consent_required"


def consent_required_application(response: httpx.Response) -> str | None:
    """Return the application Core names in a consent refusal, else ``None``.

    A consent refusal is a 403 whose JSON body has ``error.code == "resource_consent_required"``;
    the application is the first entry of ``error.applications``. Anything that does not read
    as such (another status, an unread or malformed body, a missing or empty list, a non-string
    entry) is not a consent case. The caller must have read the body.
    """
    if response.status_code != HTTPStatus.FORBIDDEN:
        return None
    try:
        error = response.json()["error"]
        if error.get("code") != _CONSENT_REQUIRED_CODE:
            return None
        applications = error.get("applications")
    except (ValueError, KeyError, TypeError, AttributeError, httpx.ResponseNotRead):
        return None
    if not isinstance(applications, list) or not applications:
        return None
    application = applications[0]
    return application if isinstance(application, str) and application else None
