from aidial_client.types.application import Application
from aidial_client.types.deployment import Deployment

from quickapp.common.cache import CacheService


class DialAppMetadataCacheService(CacheService[Deployment | Application]):
    pass
