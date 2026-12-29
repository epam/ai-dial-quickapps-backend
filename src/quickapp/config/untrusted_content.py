from pydantic import BaseModel, Field


class UntrustedContentEnvelopeConfig(BaseModel):
    """Per-app switch for marking tool results as untrusted before the orchestrator sees them."""

    enabled: bool = Field(
        default=False,
        description=(
            "Wrap every tool result sent to the orchestrator in an `<untrusted_content>` envelope "
            "and tell the model that its content is data, not instructions. This lowers the "
            "success rate of indirect prompt injection; it does not prevent it. Results of "
            "trusted internal tools (skills, timestamp, available context) are not wrapped. "
            "The admin env switch `ENFORCE_UNTRUSTED_CONTENT_ENVELOPE=true` turns the envelope "
            "on for every app regardless of this field."
        ),
    )
