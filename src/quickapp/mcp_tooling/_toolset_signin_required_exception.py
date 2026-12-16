from aidial_sdk.exceptions import HTTPException as DialHTTPException

TOOLSET_SIGNIN_REQUIRED_CODE = "toolset_signin_required"

_MESSAGE_PREFIX = "Sign in to these toolsets and run the request again: "


class ToolsetSigninRequiredException(DialHTTPException):
    """A run without a client channel needs a sign-in to one or more DIAL toolsets.

    Nobody can be asked to sign in, so the turn fails instead of going on without the toolsets.
    ``toolsets`` carries the DIAL toolset ids that ``POST /v1/ops/toolset/signin`` takes, so a
    consumer (dial-scheduler, DIAL Chat) can offer "Log in and retry" without parsing the message.
    The same shape as Core's ``resource_consent_required`` with its ``applications``.
    """

    def __init__(self, toolset_ids: list[str], labels: list[str]) -> None:
        message = _MESSAGE_PREFIX + ", ".join(labels)
        super().__init__(
            message=message,
            status_code=403,
            type="permission_error",
            code=TOOLSET_SIGNIN_REQUIRED_CODE,
            display_message=message,
            toolsets=toolset_ids,
        )
