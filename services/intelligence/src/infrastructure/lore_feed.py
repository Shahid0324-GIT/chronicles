"""Reads a text from the data a site's own pages are built from, instead of the page.

Which addresses to ask is written in the site's settings, never here. Only texts the site
lists for readers are asked for, one request at a time. A refusal or anything that is not
data ends the reading.
"""

import asyncio
import re
from collections.abc import Iterator
from typing import Any

import httpx
from pydantic import BaseModel, Field

from src.application.research import SourceRejected

AGENT = "lore-reader/0.1"
# Keys whose words are file names, links or game bookkeeping rather than text to read.
SKIPPED = frozenset(
    "icon audio route type next reward source additions upgrade ascension recipe".split()
)
CODE = re.compile(r"^(UI_|FIGHT_|[A-Z0-9_]{6,}$)")
TAG = re.compile(r"<[^>]{1,60}>")
# Reading aids and link marks set inside the words.
MARK = re.compile(r"\{(?:RUBY|LINK)#[^{}]*\}|\{/LINK\}")
# Placeholders a page fills in: the player's name and wording that differs by gender.
NAME = re.compile(r"\{NICKNAME\}")
CHOICE = re.compile(r"\{[MF]#([^{}]*)\}\{[MF]#([^{}]*)\}")


def clean(text: str) -> str:
    text = NAME.sub("Traveler", MARK.sub("", TAG.sub("", text.replace("\\n", "\n"))))
    return CHOICE.sub(r"\1/\2", text).strip().removeprefix("#")


class Follow(BaseModel):
    """A value found in a reply that names a further text, put into ``request``."""

    field: str
    request: str


class FeedRule(BaseModel):
    """For entries whose address contains ``match``; ``{id}`` is the entry's number."""

    match: str
    requests: list[str] = Field(min_length=1)
    follow: list[Follow] = Field(default_factory=list)


def lines(value: Any, key: str = "") -> Iterator[str]:
    """The readable strings of a reply in order, with a speaker where one is named."""
    if key in SKIPPED:
        return
    if isinstance(value, str):
        text = clean(value)
        if text and not CODE.match(text):
            yield from (line.strip() for line in text.split("\n") if line.strip())
    elif isinstance(value, list):
        for item in value:
            yield from lines(item, key)
    elif isinstance(value, dict):
        speaker, said = value.get("role"), value.get("text")
        if isinstance(speaker, str) and speaker and isinstance(said, list):
            yield from (f"{speaker}: {line}" for line in lines(said))
            return
        for name, item in value.items():
            yield from lines(item, name)


def values(reply: Any, field: str) -> Iterator[str]:
    if isinstance(reply, dict):
        for name, item in reply.items():
            if name == field and isinstance(item, str | int) and item != "":
                yield str(item)
            else:
                yield from values(item, field)
    elif isinstance(reply, list):
        for item in reply:
            yield from values(item, field)


class Feed:
    def __init__(
        self, pause: float = 0.5, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.pause = pause
        self.client = httpx.AsyncClient(
            transport=transport, timeout=40, trust_env=False, headers={"User-Agent": AGENT}
        )

    async def close(self) -> None:
        await self.client.aclose()

    async def _data(self, url: str) -> Any:
        """One reply's data, or None where the site has nothing at the address."""
        try:
            response = await self.client.get(url)
        except httpx.HTTPError:
            raise SourceRejected("source_unavailable") from None
        await asyncio.sleep(self.pause)
        if response.status_code == 404:
            return None
        if response.status_code >= 400 or "json" not in response.headers.get("content-type", ""):
            # The site is refusing or showing something other than data; nothing more is asked.
            raise SystemExit(f"{url} refused ({response.status_code}); stopping")
        try:
            return response.json().get("data")
        except (ValueError, AttributeError):
            raise SourceRejected("source_response_rejected") from None

    async def text(self, address: str, rule: FeedRule, number: str) -> str:
        replies = []
        for request in rule.requests:
            replies.append(await self._data(address + request.replace("{id}", number)))
        for follow in rule.follow:
            for value in dict.fromkeys(v for reply in replies for v in values(reply, follow.field)):
                replies.append(await self._data(address + follow.request.replace("{value}", value)))
        found = dict.fromkeys(line for reply in replies for line in lines(reply))
        if not found:
            raise SourceRejected("source_has_no_usable_text")
        return "\n".join(found)
