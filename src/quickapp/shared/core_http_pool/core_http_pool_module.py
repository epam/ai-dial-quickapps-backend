from injector import Binder, Module, multiprovider, singleton

from quickapp.common.base_finalizer import BaseFinalizer
from quickapp.shared.core_http_pool._core_http_pool_settings import CoreHttpPoolSettings
from quickapp.shared.core_http_pool.core_http_pool import CoreHttpPool, CoreHttpPoolShutdown


class CoreHttpPoolModule(Module):
    """DI bindings for the connection pool shared by the DIAL Core clients.

    Process-level: one pool for the life of the app, closed by ``CoreHttpPoolShutdown``. Its
    consumers are the modules that build Core clients (``AppModule``, ``AgentModule``,
    ``DeploymentClientModule``).
    """

    def configure(self, binder: Binder) -> None:
        binder.bind(CoreHttpPoolSettings, CoreHttpPoolSettings, scope=singleton)
        binder.bind(CoreHttpPool, CoreHttpPool, scope=singleton)

    @multiprovider
    def _provide_finalizers(self, shutdown: CoreHttpPoolShutdown) -> list[BaseFinalizer]:
        return [shutdown]
