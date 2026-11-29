"""The researcher: search the web for more pages about a request, for the reader to pick.

It finds and screens pages but reads none of them. A page is offered only after its
site's crawl rules allow reading it, and the reader chooses which to use.
"""

from collections.abc import Callable
from typing import Protocol
from urllib.parse import urlsplit

from src.application.guide import Kind
from src.application.guide_research import mentions_name, short_title
from src.application.research import SourceRejected
from src.application.research_contracts import StructuredModel
from src.application.site_suggest import refusal

Report = Callable[[str], None]
SCREENED = 16
OFFERED = 8
SHOWN_REFUSED = 4
QUERIES: dict[Kind, tuple[str, ...]] = {
    "character": (
        "{story} {subject} character biography abilities",
        "{story} {subject} wiki",
        "{story} {subject} analysis explained",
    ),
    "arc": (
        "{story} {subject} arc summary",
        "{story} {subject} wiki plot",
        "{story} {subject} explained",
    ),
    "summary": ("{story} story summary", "{story} wiki characters", "{story} world explained"),
}
# Already read, or pages that hold video, pictures or short posts rather than text.
SKIPPED = (
    "wikipedia.org",
    "youtube.com",
    "youtu.be",
    "facebook.com",
    "instagram.com",
    "tiktok.com",
    "twitter.com",
    "x.com",
    "pinterest.com",
    "amazon.com",
)


class Found(StructuredModel):
    title: str
    url: str


class Candidate(StructuredModel):
    title: str
    url: str
    site: str
    allowed: bool
    # Why it cannot be read, when it cannot.
    reason: str = ""


class WebSearch(Protocol):
    async def search(self, query: str) -> list[Found]: ...


class Permission(Protocol):
    async def refused(self, url: str) -> str:
        """Why the site's rules do not allow reading this page; empty when they do."""
        ...


def _host(url: str) -> str:
    return (urlsplit(url).hostname or "").removeprefix("www.")


def _about(found: Found, story: str, subject: str) -> bool:
    words = f"{found.title} {found.url}".replace("_", " ").replace("-", " ")
    return mentions_name(words, short_title(story)) or bool(
        subject and mentions_name(words, subject)
    )


async def research(
    kind: Kind,
    story: str,
    subject: str,
    search: WebSearch,
    permission: Permission,
    say: Report,
) -> list[Candidate]:
    results: dict[str, Found] = {}
    failure: SourceRejected | None = None
    for template in QUERIES[kind]:
        query = " ".join(template.format(story=short_title(story), subject=subject).split())
        say(f"Searching for {query}")
        try:
            for found in await search.search(query):
                address = found.url.split("#")[0]
                host = _host(address)
                if (
                    address.startswith("https://")
                    and not any(host == s or host.endswith("." + s) for s in SKIPPED)
                    and _about(found, story, subject)
                ):
                    results.setdefault(address, Found(title=found.title[:200], url=address))
        except SourceRejected as error:
            failure = error
            break
    if failure and not results:
        raise failure
    allowed: list[Candidate] = []
    refused: list[Candidate] = []
    for found in list(results.values())[:SCREENED]:
        reason = refusal(found.url) or await permission.refused(found.url)
        candidate = Candidate(
            title=found.title or _host(found.url),
            url=found.url,
            site=_host(found.url),
            allowed=not reason,
            reason=reason,
        )
        (refused if reason else allowed).append(candidate)
    return [*allowed[:OFFERED], *refused[:SHOWN_REFUSED]]
