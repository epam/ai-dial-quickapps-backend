from injector import Module

from quickapp.shared.config_resolvers.config_resolvers_module import ConfigResolversModule
from quickapp.shared.core_http_pool import CoreHttpPoolModule
from quickapp.shared.deployment_client.deployment_client_module import DeploymentClientModule
from quickapp.shared.external_fetch.external_fetch_module import ExternalFetchModule
from quickapp.shared.file_transfer import FileTransferModule
from quickapp.shared.home_path.home_path_module import HomePathModule
from quickapp.shared.user_access.user_access_module import UserAccessModule

# Cross-cutting utility DI modules. ``app_factory`` splices this array into its module
# list, so future utility modules join by appending here rather than being registered
# individually.
shared_module: list[Module] = [
    ConfigResolversModule(),
    CoreHttpPoolModule(),
    DeploymentClientModule(),
    ExternalFetchModule(),
    FileTransferModule(),
    HomePathModule(),
    UserAccessModule(),
]
