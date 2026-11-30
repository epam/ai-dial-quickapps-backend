"""Fetch + scheme-classify helper for the built-in ``internal_web_fetch`` tool.

Wraps :class:`ExternalUrlFetcher` with URL-scheme classification. The fetcher
owns the request-scoped cache. It raises only domain errors — its own
:class:`WebContentFetchError`, or the fetcher's ``ExternalFetchError`` /
``ExternalFetchDisabledError`` — leaving the tool to translate them into its
parameter-error shape.
"""

from injector import inject

from quickapp.common.dial_settings import DialSettings
from quickapp.common.url_classification import UrlScheme, classify_url
from quickapp.common.url_sanitization import sanitize_url
from quickapp.shared.external_fetch.external_url_fetcher import ExternalUrlFetcher, FetchedBytes


class WebContentFetchError(Exception):
    """A URL cannot be fetched because it is not an external http(s) resource."""


@inject
class WebContentFetcher:
    """Classify + fetch helper shared by the built-in web tools.

    Reuses the egress policy of :class:`ExternalUrlFetcher` (admin switch,
    per-app opt-out, host allowlist, SSRF guard, size / redirect / timeout caps)
    verbatim; adds scheme classification. Fetch caching belongs to the shared
    external fetcher.
    """

    def __init__(self, external_fetcher: ExternalUrlFetcher, dial_settings: DialSettings) -> None:
        self.__external_fetcher = external_fetcher
        self.__dial_url = dial_settings.url

    async def fetch_external(self, url: str) -> FetchedBytes:
        """Classify ``url`` and fetch it, caching successful fetches per request.

        Raises :class:`WebContentFetchError` for DIAL / unsupported URLs and
        propagates ``ExternalFetchError`` / ``ExternalFetchDisabledError`` for
        egress failures.
        """
        scheme = classify_url(url, self.__dial_url)
        if scheme in (UrlScheme.DIAL, UrlScheme.DIAL_APPDIR_RELATIVE):
            raise WebContentFetchError(
                f"URL {url} already points to a file in DIAL storage and does not "
                "need fetching. Access it with your available workspace tools."
            )
        if scheme == UrlScheme.UNSUPPORTED:
            raise WebContentFetchError(
                f"URL scheme not supported: {sanitize_url(url)}. "
                "Only http(s) URLs can be fetched."
            )

        return await self.__external_fetcher.fetch(url)
