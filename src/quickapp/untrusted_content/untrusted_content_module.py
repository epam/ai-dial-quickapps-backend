import logging

from fastapi_injector import request_scope
from injector import Binder, Module, ProviderOf, multiprovider, singleton

from quickapp.common.abstract.base_prompt_provider import PromptPartProvider
from quickapp.common.abstract.base_transformer import PreInvocationTransformer
from quickapp.common.preview import preview_module
from quickapp.config.application import ApplicationConfig
from quickapp.untrusted_content._prompt_provider import _UntrustedContentPromptProvider
from quickapp.untrusted_content._settings import UntrustedContentSettings
from quickapp.untrusted_content._untrusted_content_envelope_transformer import (
    _UntrustedContentEnvelopeTransformer,
)

logger = logging.getLogger(__name__)


def is_envelope_enabled(settings: UntrustedContentSettings, app_config: ApplicationConfig) -> bool:
    """The admin switch forces the envelope on; otherwise the app's own flag decides."""
    if settings.enforce:
        return True
    features = app_config.features
    config = features.untrusted_content_envelope if features is not None else None
    return config is not None and config.enabled


@preview_module
class UntrustedContentModule(Module):
    """Marks tool results as untrusted content before the orchestrator sees them."""

    def configure(self, binder: Binder) -> None:
        binder.bind(UntrustedContentSettings, to=UntrustedContentSettings, scope=singleton)
        binder.bind(
            _UntrustedContentEnvelopeTransformer,
            to=_UntrustedContentEnvelopeTransformer,
            scope=request_scope,
        )
        logger.debug("UntrustedContentModule configuration completed")

    @multiprovider
    def _provide_pre_invocation_transformers(
        self,
        settings: UntrustedContentSettings,
        app_config: ApplicationConfig,
        transformer: ProviderOf[_UntrustedContentEnvelopeTransformer],
    ) -> list[PreInvocationTransformer]:
        if not is_envelope_enabled(settings, app_config):
            return []
        return [transformer.get()]

    @multiprovider
    def _provide_prompt_parts(
        self,
        settings: UntrustedContentSettings,
        app_config: ApplicationConfig,
    ) -> list[PromptPartProvider]:
        if not is_envelope_enabled(settings, app_config):
            return []
        return [_UntrustedContentPromptProvider()]
