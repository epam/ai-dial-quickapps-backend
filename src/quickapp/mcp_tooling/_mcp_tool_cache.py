from dataclasses import dataclass

from mcp.types import Tool

from quickapp.common.cache import SHORT_CACHE_TTL, Cache, CacheEntry
from quickapp.mcp_tooling._mcp_server_capabilities import MCPServerCapabilities


@dataclass(frozen=True)
class CachedMCPToolset:
    tools: tuple[Tool, ...]
    server_name: str
    server_version: str
    protocol_version: str
    supports_tools: bool
    supports_resources: bool
    supports_prompts: bool

    def to_capabilities(self, toolset_name: str) -> MCPServerCapabilities:
        return MCPServerCapabilities(
            toolset_name=toolset_name,
            server_name=self.server_name,
            server_version=self.server_version,
            protocol_version=self.protocol_version,
            supports_tools=self.supports_tools,
            supports_resources=self.supports_resources,
            supports_prompts=self.supports_prompts,
        )


class _MCPToolCacheService:
    """Process-level TTL cache of MCP server tool lists and capabilities."""

    def __init__(self, ttl: float = SHORT_CACHE_TTL) -> None:
        self._cache: Cache[CachedMCPToolset] = Cache()
        self._ttl = ttl

    def get(self, key: str) -> CachedMCPToolset | None:
        entry = self._cache.get(key)
        if entry is not None and not entry.is_expired():
            return entry.value
        return None

    def put(self, key: str, value: CachedMCPToolset) -> None:
        self._cache.put(key, CacheEntry(value, self._ttl))
