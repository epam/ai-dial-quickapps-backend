from fastapi_injector import request_scope
from injector import Binder, Module, multiprovider

from quickapp.common.base_initializer import ConfigurationInitializer
from quickapp.common.dial_request_fields import ORCHESTRATOR_MODEL_KEY
from quickapp.core.application import Configuration
from quickapp.core.orchestrator_model._options_initializer import (
    _OrchestratorModelOptionsInitializer,
)


class OrchestratorModelModule(Module):
    """Advertises the orchestrator model picker through `/configuration`.

    The property is only contributed when the app offers more than one model, so a single-model
    app shows no picker and receives no pick. Resolving the pick for a completion request is
    done by the request context setup, not here.
    """

    def configure(self, binder: Binder) -> None:
        binder.bind(
            _OrchestratorModelOptionsInitializer,
            to=_OrchestratorModelOptionsInitializer,
            scope=request_scope,
        )

    @multiprovider
    def _provide_configuration_initializers(
        self, initializer: _OrchestratorModelOptionsInitializer
    ) -> list[ConfigurationInitializer]:
        return [initializer]

    @multiprovider
    def _provide_model_configuration(
        self, initializer: _OrchestratorModelOptionsInitializer
    ) -> list[Configuration]:
        if len(initializer.options) < 2:
            return []
        return [
            Configuration(
                {
                    "properties": {
                        ORCHESTRATOR_MODEL_KEY: {
                            "title": "Model",
                            "type": "string",
                            "oneOf": [
                                {"const": o.deployment_id, "title": o.title}
                                for o in initializer.options
                            ],
                            "default": initializer.default_option_id,
                        }
                    }
                }
            )
        ]
