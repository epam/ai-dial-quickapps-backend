from injector import Module, multiprovider

from quickapp.common.base_initializer import ConfigurationInitializer
from quickapp.common.dial_request_fields import ORCHESTRATOR_MODEL_KEY
from quickapp.core.agent.orchestrator_model_resolver import OrchestratorModelResolver
from quickapp.core.application import Configuration


class OrchestratorModelConfigurationModule(Module):
    """Advertises the orchestrator model picker through `/configuration`.

    The property is only contributed when the app offers more than one accessible model, so a
    single-model app shows no picker and receives no pick.
    """

    @multiprovider
    def _provide_configuration_initializers(
        self, resolver: OrchestratorModelResolver
    ) -> list[ConfigurationInitializer]:
        return [resolver]

    @multiprovider
    def _provide_model_configuration(
        self, resolver: OrchestratorModelResolver
    ) -> list[Configuration]:
        if len(resolver.options) < 2:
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
                                for o in resolver.options
                            ],
                            "default": resolver.default_option_id,
                        }
                    }
                }
            )
        ]
