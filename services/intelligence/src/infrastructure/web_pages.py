"""Reads one web page the reader chose, under the same fetch rules as every source.

Sites whose terms or rules refuse automated reading are turned away by name, and any
other page is read only when its robots rules allow it. A page that builds its text
with scripts is opened in a sealed headless browser (Playwright) under the same rules:
its own site only, read requests only, and a bot check ends the attempt.
"""

from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from src.application.guide import Article, Block
from src.application.research import SourceRejected
from src.application.site_suggest import refusal
from src.infrastructure.sources import PublicDocumentFetcher, PublicSourcePolicy

MAX_BYTES = 3_000_000
MAX_CHARS = 200_000
# Shorter lines are mostly menus, labels and buttons.
PARAGRAPH = 80
# Fewer paragraphs than this suggests the text arrives through scripts.
ENOUGH = 3
# Parts of a page that surround its text.
FURNITURE = "script, style, nav, header, footer, aside, form, svg, noscript, figure, button"
EMPTY = "source_has_no_usable_text"


def page_text(markup: str) -> tuple[str, list[Block]]:
    """A page's title and the paragraphs of its main part, one block each."""
    soup = BeautifulSoup(markup, "html.parser")
    title = " ".join(soup.title.get_text().split()) if soup.title else ""
    for item in soup.select(FURNITURE):
        item.decompose()

    def prose(part: Tag) -> int:
        return sum(len(p.get_text()) for p in part.find_all("p"))

    body = soup.body or soup
    # The marked article with the most prose, unless the page keeps its prose elsewhere.
    marked = max(soup.select("article, main, [role=main]"), key=prose, default=None)
    main = marked if marked is not None and prose(marked) * 2 >= prose(body) else body
    blocks: dict[str, Block] = {}
    heading = ""
    for element in main.find_all(["h1", "h2", "h3", "p", "li", "dd", "td"]):
        if element.find(["p", "li", "table"]):
            continue
        line = " ".join(element.get_text(" ").split())
        if element.name.startswith("h"):
            heading = line[:200]
        elif len(line) >= PARAGRAPH:
            blocks.setdefault(line, Block((heading,) if heading else (), line[:4000]))
    return title, list(blocks.values())[:400]


class WebPages:
    def __init__(self, fetcher: PublicDocumentFetcher | None = None) -> None:
        self.fetcher = fetcher

    async def read(self, url: str) -> Article:
        if refusal(url):
            raise SourceRejected("source_refuses_automated_reading")
        host = urlsplit(url).hostname or ""
        fetcher = self.fetcher or PublicDocumentFetcher(
            PublicSourcePolicy([host]), MAX_BYTES, MAX_CHARS
        )
        # Any refusal here, such as a crawl rule, an error status or a bot check, is final.
        markup, address = await fetcher.get_html(url)
        # A redirect to a site that refuses readers is not followed into use.
        if refusal(address):
            raise SourceRejected("source_refuses_automated_reading")
        title, blocks = page_text(markup)
        if len(blocks) < ENOUGH:
            try:
                built_title, built = page_text(await fetcher.render_html(address))
            except SourceRejected:
                if not blocks:
                    raise
            else:
                if len(built) > len(blocks):
                    title, blocks = built_title or title, built
        if not blocks:
            raise SourceRejected(EMPTY)
        return Article(
            title=title[:300] or host,
            url=address,
            language="web",
            licence="Not stated",
            revision="",
            blocks=blocks,
        )
