import logging
from hashlib import sha256
from typing import Any

from aidial_client.types.metadata import FileMetadata
from aidial_sdk.chat_completion import Attachment, ToolCall
from pydantic import BaseModel, Field, PrivateAttr

from quickapp.common.payload_logging import log_payload
from quickapp.common.utils import canonical_url

logger = logging.getLogger(__name__)


class StateHolder(BaseModel):
    attachments: list[Attachment] = Field(default_factory=list)
    tool_calls: list[ToolCall] = Field(default_factory=list)
    _state: dict[str, Any] = PrivateAttr(default_factory=dict)
    _file_data_dict: dict[str, bytes] = PrivateAttr(default_factory=dict)
    _file_metadata_dict: dict[str, FileMetadata] = PrivateAttr(default_factory=dict)
    _file_content_type_dict: dict[str, str] = PrivateAttr(default_factory=dict)
    _folder_listings: dict[str, list[Any]] = PrivateAttr(default_factory=dict)

    def add_state(self, key: str, value: Any) -> None:
        logger.debug("Added state [%s] (type=%s)", key, type(value).__name__)
        log_payload(logger, "Added state [%s]=%s", key, value)
        self._state[key] = value

    def get_state(self) -> dict[str, Any]:
        logger.debug("Read state keys: %s", list(self._state))
        log_payload(logger, "Read state: %s", self._state)
        return self._state

    def get_file_data(self, url: str | None = None, key: str | None = None) -> bytes | None:
        if not url and not key:
            raise RuntimeError("Either url or key should be defined.")
        if not key and url:
            key = self._get_file_key_by_url(url)
        if key:
            file_data = self._file_data_dict.get(key)
            if file_data:
                return file_data
        return None

    def store_file_data(
        self,
        url: str,
        file_data: bytes,
        metadata: FileMetadata | None = None,
        content_type: str | None = None,
    ) -> None:
        key = self._get_file_key_by_url(url)
        self._file_data_dict[key] = file_data
        if metadata is not None:
            self._file_metadata_dict[key] = metadata
        resolved_type = content_type
        if resolved_type is None and metadata is not None:
            resolved_type = getattr(metadata, "content_type", None)
        if resolved_type:
            self._file_content_type_dict[key] = resolved_type

    def get_file_metadata(self, url: str) -> FileMetadata | None:
        key = self._get_file_key_by_url(url)
        return self._file_metadata_dict.get(key)

    def get_content_type(self, url: str) -> str | None:
        key = self._get_file_key_by_url(url)
        return self._file_content_type_dict.get(key)

    def invalidate_file_data(self, url: str) -> None:
        key = self._get_file_key_by_url(url)
        self._file_data_dict.pop(key, None)
        self._file_metadata_dict.pop(key, None)
        self._file_content_type_dict.pop(key, None)

    def get_folder_listing(self, folder_url: str) -> list[Any] | None:
        entries = self._folder_listings.get(canonical_url(folder_url))
        return list(entries) if entries is not None else None

    def store_folder_listing(self, folder_url: str, entries: list[Any]) -> None:
        self._folder_listings[canonical_url(folder_url)] = list(entries)

    def invalidate_folder_listing(self, url: str) -> None:
        target = canonical_url(url)
        target_prefix = target if target.endswith("/") else f"{target}/"
        stale = [
            folder
            for folder in self._folder_listings
            if target.startswith(folder) or folder.startswith(target_prefix)
        ]
        for folder in stale:
            del self._folder_listings[folder]

    @staticmethod
    def _get_file_key_by_url(url: str) -> str:
        # Canonical, so a decoded (`My Project`) and an encoded (`My%20Project`) spelling of
        # the same file share one entry, and a write through either one invalidates it.
        return sha256(canonical_url(url).encode('utf-8')).hexdigest()
