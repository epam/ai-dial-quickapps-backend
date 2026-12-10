from fastapi_injector import request_scope
from injector import Binder, Module, multiprovider

from quickapp.common.base_initializer import ConfigurationInitializer
from quickapp.common.dial_request_fields import ORCHESTRATOR_MODEL_KEY
from quickapp.core.agent.orchestrator_model_options import OrchestratorModelOptions
from quickapp.core.application import Configuration


class OrchestratorModelConfigurationModule(Module):
    """Advertises the orchestrator model picker through `/configuration`.

    The property is only contributed when the app offers more than one accessible model, so a
    single-model app shows no picker and receives no pick.
    """

    def configure(self, binder: Binder) -> None:
        binder.bind(OrchestratorModelOptions, to=OrchestratorModelOptions, scope=request_scope)

    @multiprovider
    def _provide_configuration_initializers(
        self, options: OrchestratorModelOptions
    ) -> list[ConfigurationInitializer]:
        return [options]

    @multiprovider
    def _provide_model_configuration(
        self, options: OrchestratorModelOptions
    ) -> list[Configuration]:
        if len(options.options) < 2:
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
                                for o in options.options
                            ],
                            "default": options.default_option_id,
                        }
                    }
                }
            )
        ]
