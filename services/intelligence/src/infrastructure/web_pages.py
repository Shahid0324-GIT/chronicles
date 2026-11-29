"""Reads one web page the reader chose, under the same fetch rules as every source.

Sites whose terms or rules refuse automated reading are turned away by name, and any
other page is read only when its robots rules allow it.
"""

from urllib.parse import urlsplit

from src.application.guide import Article, Block
from src.application.research import SourceRejected
from src.application.site_suggest import refusal
from src.infrastructure.sources import PublicDocumentFetcher, PublicSourcePolicy

MAX_BYTES = 3_000_000
MAX_CHARS = 200_000
# Shorter lines are mostly menus, labels and buttons.
PARAGRAPH = 80


def paragraphs(text: str) -> list[Block]:
    lines = (" ".join(line.split()) for line in text.split("\n"))
    return [Block((), line[:4000]) for line in lines if len(line) >= PARAGRAPH][:400]


class WebPages:
    async def read(self, url: str) -> Article:
        if refusal(url):
            raise SourceRejected("source_refuses_automated_reading")
        host = urlsplit(url).hostname or ""
        fetcher = PublicDocumentFetcher(PublicSourcePolicy([host]), MAX_BYTES, MAX_CHARS)
        document = await fetcher.fetch(url)
        blocks = paragraphs(document.text)
        if not blocks:
            raise SourceRejected("source_has_no_usable_text")
        return Article(
            title=document.title[:300] or host,
            url=document.url,
            language="web",
            licence="Not stated",
            revision="",
            blocks=blocks,
        )
