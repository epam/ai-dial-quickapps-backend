import logging

from fastapi_injector import request_scope
from injector import Binder, Module, multiprovider, provider, singleton

from quickapp.common.abstract.folder_listing_provider import FolderListingProvider
from quickapp.common.abstract.response_recovery import ResponseRecovery
from quickapp.common.base_finalizer import BaseFinalizer
from quickapp.common.project_context import PROJECT_CONTEXT
from quickapp.dial_core_services._client_channel_settings import ClientChannelSettings
from quickapp.dial_core_services._folder_listing_provider import DialFolderListingProvider
from quickapp.dial_core_services._resource_consent_recovery import ResourceConsentRecovery
from quickapp.dial_core_services.attachment_service import AttachmentService
from quickapp.dial_core_services.client_channel_questions import ClientChannelQuestions
from quickapp.dial_core_services.client_channel_service import ClientChannelService
from quickapp.dial_core_services.core_http_pool import CoreHttpPool, CoreHttpPoolShutdown
from quickapp.dial_core_services.deployment_names_service import DeploymentNamesCoreService
from quickapp.dial_core_services.dial_file_promoter import DialFilePromoter
from quickapp.dial_core_services.dial_file_service import DialFileService
from quickapp.dial_core_services.dial_prompt_loader import DialPromptLoader
from quickapp.dial_core_services.project_files import ProjectFilesClient
from quickapp.dial_core_services.storage._routed_file_storage import RoutedFileStorage
from quickapp.dial_core_services.storage._v1_file_storage import V1FileStorage
from quickapp.dial_core_services.storage.file_storage import FileStorage
from quickapp.dial_core_services.storage.project_file_storage import ProjectFileStorage
from quickapp.dial_core_services.tool_config_service import ToolConfigCoreService

logger = logging.getLogger(__name__)


class DialCoreServicesModule(Module):
    def configure(self, binder: Binder) -> None:
        binder.bind(ToolConfigCoreService, ToolConfigCoreService, scope=singleton)
        binder.bind(DeploymentNamesCoreService, DeploymentNamesCoreService, scope=singleton)
        binder.bind(AttachmentService, AttachmentService, scope=request_scope)
        binder.bind(ProjectFilesClient, ProjectFilesClient, scope=request_scope)
        binder.bind(V1FileStorage, V1FileStorage, scope=request_scope)
        binder.bind(ProjectFileStorage, ProjectFileStorage, scope=request_scope)
        binder.bind(DialFileService, DialFileService, scope=request_scope)
        binder.bind(DialFilePromoter, DialFilePromoter, scope=request_scope)
        binder.bind(DialPromptLoader, DialPromptLoader, scope=request_scope)
        binder.bind(CoreHttpPool, CoreHttpPool, scope=singleton)
        binder.bind(ClientChannelSettings, ClientChannelSettings, scope=singleton)
        binder.bind(ClientChannelService, ClientChannelService, scope=request_scope)
        binder.bind(ClientChannelQuestions, ClientChannelQuestions, scope=request_scope)
        binder.bind(ResourceConsentRecovery, ResourceConsentRecovery, scope=request_scope)
        binder.bind(
            FolderListingProvider,  # type: ignore[type-abstract]
            to=DialFolderListingProvider,
            scope=request_scope,
        )

    @multiprovider
    def __provide_response_recoveries(
        self, consent: ResourceConsentRecovery
    ) -> list[ResponseRecovery]:
        """The Core refusals the app's ``AsyncDial`` recovers from, in the order they are tried."""
        return [consent]

    @multiprovider
    def __provide_finalizers(self, shutdown: CoreHttpPoolShutdown) -> list[BaseFinalizer]:
        return [shutdown]

    @provider
    @request_scope
    def __provide_file_storage(
        self,
        v1: V1FileStorage,
        project_storage: ProjectFileStorage,
        project: PROJECT_CONTEXT,
    ) -> FileStorage:
        """v1 for ``files/…``; the request's project (if any) through v2; any other
        ``projects/…`` URL is refused."""
        return RoutedFileStorage(v1, project_storage, project)
