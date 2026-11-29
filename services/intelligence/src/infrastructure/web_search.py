"""Web search through Groq's built-in search tool, and a site's crawl-rule check.

Search results come from the provider's own search service, so no search engine page is
automated. Only the addresses it returns are used; the model's own wording is ignored.
"""

from typing import Any
from urllib.parse import urlsplit

import httpx

from src.application.research import SourceRejected
from src.application.researcher import Found
from src.infrastructure.config.settings import Settings
from src.infrastructure.sources import PublicDocumentFetcher, PublicSourcePolicy

ENDPOINT = "https://api.groq.com/openai/v1/chat/completions"
REFUSALS = {
    "robots_disallowed": "its crawl rules refuse automated reading",
    "robots_unavailable": "its crawl rules could not be read",
    "source_rate_limited": "it is asking readers to slow down",
}


def results_of(reply: Any) -> list[Found]:
    """The addresses the search tool returned, from whichever calls it made."""
    found: list[Found] = []
    try:
        tools = reply["choices"][0]["message"].get("executed_tools") or []
        for tool in tools:
            for item in (tool.get("search_results") or {}).get("results") or []:
                if isinstance(item.get("url"), str):
                    found.append(Found(title=str(item.get("title") or ""), url=item["url"]))
    except (KeyError, IndexError, TypeError, AttributeError):
        raise SourceRejected("search_reply_unreadable") from None
    return found


class GroqSearch:
    def __init__(self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None):
        self.settings, self.transport = settings, transport

    async def search(self, query: str) -> list[Found]:
        key = self.settings.groq_api_key_1
        if key is None or not self.settings.groq_model:
            raise SourceRejected("search_not_configured")
        body = {
            "model": self.settings.groq_model,
            "messages": [
                {
                    "role": "user",
                    "content": f"Search the web once for: {query[:300]}\nThen reply: done",
                }
            ],
            "tools": [{"type": "browser_search"}],
            "tool_choice": "required",
            "max_completion_tokens": 700,
            "reasoning_effort": "low",
        }
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=90, trust_env=False
            ) as client:
                response = await client.post(
                    ENDPOINT,
                    json=body,
                    headers={"Authorization": "Bearer " + key.get_secret_value()},
                )
            if response.status_code == 429:
                raise SourceRejected("search_rate_limited")
            response.raise_for_status()
            return results_of(response.json())
        except (httpx.HTTPError, ValueError):
            raise SourceRejected("search_unavailable") from None


class RobotsPermission:
    """Reads each site's crawl rules; the page itself is not fetched."""

    def __init__(self) -> None:
        self.fetchers: dict[str, PublicDocumentFetcher] = {}

    async def refused(self, url: str) -> str:
        host = urlsplit(url).hostname or ""
        fetcher = self.fetchers.setdefault(
            host, PublicDocumentFetcher(PublicSourcePolicy([host]), 600_000, 10_000)
        )
        try:
            await fetcher.permits(url)
        except SourceRejected as error:
            return REFUSALS.get(str(error), "it cannot be read safely")
        except OSError:
            return "it could not be reached"
        return ""
