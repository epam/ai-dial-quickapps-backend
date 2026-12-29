from tests.component_tests.harness.app_client import AppClient
from tests.component_tests.harness.recording import Recording


class ComponentCase:
    """One component test: the app and its recorded Core traffic."""

    def __init__(self, client: AppClient, recorded: Recording) -> None:
        self.client = client
        self.recorded = recorded
