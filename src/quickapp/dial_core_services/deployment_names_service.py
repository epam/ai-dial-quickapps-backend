from aidial_client import AsyncDial
from injector import ProviderOf, inject


@inject
class DeploymentNamesCoreService:
    """Lists the deployments DIAL Core lets the calling user access (``GET /v1/deployment-names``).

    The request carries the calling user's credentials via the per-request ``AsyncDial`` client.
    """

    def __init__(self, dial_client_provider: ProviderOf[AsyncDial]):
        self.__dial_client_provider: ProviderOf[AsyncDial] = dial_client_provider

    async def list_names(self) -> list[str]:
        """Return accessible model, application and toolset ids as DIAL Core reports them (may be URL-quoted).

        Raises ``DialException`` on transport or HTTP failure and on an unexpected response body.
        """
        dial_client = self.__dial_client_provider.get()
        names = await dial_client.deployments.list_names(
            # Kinds a configured tool can point at; Core does not enumerate toolsets unless requested.
            types=["model", "application", "toolset"]
        )
        return [item.id for item in names]
