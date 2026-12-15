import logging

from fastapi import FastAPI
from injector import inject

from quickapp.common.base_initializer import StartupInitializer
from quickapp.common.initialization_issue import InitializationIssue

from ._controller import _Controller

logger = logging.getLogger(__name__)


@inject
class _Initializer(StartupInitializer):

    def __init__(self, app: FastAPI, controller: _Controller):
        self.app = app
        self.controller = controller

    async def initialize(self) -> list[InitializationIssue]:
        logger.debug("Initializing Configuration Support API")
        self.controller.register_routes(self.app)
        logger.debug("Configuration Support API initialized")
        return []
