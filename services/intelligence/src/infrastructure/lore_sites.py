"""Reads the sites a person approved for lore research.

No site is named in code: ``_lore/sites.json`` in the git-ignored library says which list
pages offer texts. Pages built by scripts are opened in headless Chrome, slowly, one at a
time. A refusing site, an error status, a bot check or an unreleased-content setting that is
not off ends the reading. Texts are kept on disk, so a page is asked for once.
"""

import asyncio
import hashlib
import json
import re
from collections.abc import Callable
from dataclasses import asdict
from datetime import date
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from playwright.async_api import Browser, Page, Playwright, Route, async_playwright
from playwright.async_api import Error as PlaywrightError
from pydantic import BaseModel, Field

from src.application.lore_agent import Entry
from src.application.lore_agent import Page as TextPage
from src.application.research import SourceRejected
from src.application.site_suggest import refusal
from src.infrastructure.lore_feed import Feed, FeedRule
from src.infrastructure.web_search import RobotsPermission

PAUSE = 2.5
MAX_SECTIONS = 40
MAX_SCROLLS = 600
# Reading stops after this many pages in a row could not be read.
MAX_FAILURES = 15
LOAD_MS = 25_000
# A section number past the last shows nothing, so it is not waited on for long.
SECTION_MS = 8_000
# What a bot check shows a reader, and what its page is built from. A script elsewhere on an
# ordinary page that merely mentions a captcha is neither.
CHALLENGE_WORDS = ("verify you are human", "checking your browser", "just a moment", "captcha")
CHALLENGE_MARKS = ("cf-chl-", "challenge-platform/h/", 'class="g-recaptcha', 'class="h-captcha')


class Setting(BaseModel):
    """A switch the site keeps in the browser that must not be on."""

    key: str
    off: str = "off"


class Sections(BaseModel):
    """Pages whose address contains ``match`` hold further text at ``?parameter=value``.

    The values are those listed, or else 1, 2, 3 and on until the pages repeat.
    """

    match: str
    parameter: str
    values: list[str] = Field(default_factory=list)


class LoreSite(BaseModel):
    # The https origin, such as https://example.org
    address: str
    lists: dict[str, str]
    # A regular expression an address must match to be a text.
    links: str
    approved: str = Field(min_length=1)
    # Which cloud model may be sent this site's text.
    cloud: str = ""
    unreleased: Setting | None = None
    sections: list[Sections] = Field(default_factory=list)
    # Where a page's text comes from as data; entries with no rule are read as pages.
    feed: list[FeedRule] = Field(default_factory=list)


def bot_check(shown: str, markup: str) -> bool:
    shown, markup = shown.casefold(), markup.casefold()
    return any(w in shown for w in CHALLENGE_WORDS) or any(m in markup for m in CHALLENGE_MARKS)


class LoreSites:
    def __init__(
        self, sites: list[LoreSite], folder: Path, pause: float = PAUSE, feed: Feed | None = None
    ) -> None:
        for site in sites:
            if urlsplit(site.address).scheme != "https" or refusal(site.address):
                raise SourceRejected("source_refuses_automated_reading")
        self.sites, self.folder, self.pause = sites, folder, pause
        self.robots = RobotsPermission()
        self.feed = feed or Feed()
        # Crawl rules already read, one answer per feed address pattern.
        self.allowed: set[str] = set()
        self._runtime: Playwright | None = None
        self._browser: Browser | None = None
        self._page: Page | None = None

    async def close(self) -> None:
        await self.feed.close()
        if self._browser:
            await self._browser.close()
        if self._runtime:
            await self._runtime.stop()
        self._runtime = self._browser = self._page = None

    def site(self, url: str) -> LoreSite:
        for site in self.sites:
            if urlsplit(url)[:2] == urlsplit(site.address)[:2]:
                return site
        raise SourceRejected("source_url_not_approved")

    async def titles(self) -> list[Entry]:
        entries: list[Entry] = []
        for site in self.sites:
            saved = self.folder / f"index-{urlsplit(site.address).hostname}.json"
            if saved.is_file():
                entries += [Entry(**item) for item in json.loads(saved.read_text("utf-8"))]
                continue
            found: dict[str, Entry] = {}
            for kind, path in site.lists.items():
                for url, title in await self._listed(site, site.address + path):
                    found.setdefault(url, Entry(kind, title, url))
            self.folder.mkdir(parents=True, exist_ok=True)
            saved.write_text(
                json.dumps([asdict(e) for e in found.values()], ensure_ascii=False), "utf-8"
            )
            entries += found.values()
        return entries

    async def read(self, entry: Entry) -> TextPage:
        saved = self.saved_at(entry.url)
        if saved.is_file():
            return TextPage(**json.loads(saved.read_text("utf-8")))
        site = self.site(entry.url)
        rule = next((r for r in site.feed if r.match in entry.url), None)
        if rule:
            whole = await self._fed(site, entry, rule)
        else:
            texts = [await self._text(await self._open(site, entry.url))]
            for sections in site.sections:
                if sections.match in entry.url:
                    texts += await self._sections(site, entry.url, sections, texts[0])
            whole = "\n".join(dict.fromkeys(line for text in texts for line in text.split("\n")))
        page = TextPage(entry.url, whole, date.today().isoformat())
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(asdict(page), ensure_ascii=False), "utf-8")
        return page

    async def _fed(self, site: LoreSite, entry: Entry, rule: FeedRule) -> str:
        number = entry.url.split(rule.match, 1)[1].split("/")[0]
        if rule.match not in self.allowed:
            first = site.address + rule.requests[0].replace("{id}", number)
            if reason := await self.robots.refused(first):
                raise SourceRejected(reason)
            self.allowed.add(rule.match)
        return f"{entry.title}\n{await self.feed.text(site.address, rule, number)}"

    def saved_at(self, url: str) -> Path:
        return self.folder / "pages" / (hashlib.sha256(url.encode()).hexdigest() + ".json")

    async def _sections(
        self, site: LoreSite, url: str, sections: Sections, first: str
    ) -> list[str]:
        texts: list[str] = []
        lines = set(first.split("\n"))
        for value in sections.values or [str(n) for n in range(1, MAX_SECTIONS)]:
            try:
                address = f"{url}?{sections.parameter}={value}"
                text = await self._text(await self._open(site, address, SECTION_MS))
            except SourceRejected as error:
                if str(error) != "source_has_no_usable_text":
                    raise
                break
            new = set(text.split("\n")) - lines
            if not new:
                # A number past the last section shows a page already seen.
                if sections.values or value == "1":
                    continue
                break
            lines |= new
            texts.append(text)
        return texts

    async def gather(self, say: Callable[[str], None]) -> None:
        """Save every listed text, in the order the lists are given. Safe to run again."""
        entries = await self.titles()
        # Entries the site has no name for hold no text, and may not be released.
        waiting = [
            e
            for e in entries
            if not e.url.endswith("/unknown") and not self.saved_at(e.url).is_file()
        ]
        say(f"{len(entries)} texts listed, {len(waiting)} still to save")
        failed = 0
        for number, entry in enumerate(waiting, 1):
            try:
                await self.read(entry)
                failed = 0
            except (SourceRejected, PlaywrightError) as error:
                failed += 1
                say(f"  could not read {entry.url}: {str(error)[:80]}")
                if failed >= MAX_FAILURES:
                    raise SystemExit("too many texts in a row could not be read") from None
            if number % 100 == 0:
                say(f"  {number} of {len(waiting)}, now {entry.kind}")
        say("Library saved")

    def library(self) -> list[tuple[Entry, TextPage]]:
        """Every listed text already saved; nothing is fetched."""
        found: list[tuple[Entry, TextPage]] = []
        for site in self.sites:
            index = self.folder / f"index-{urlsplit(site.address).hostname}.json"
            if not index.is_file():
                continue
            for item in json.loads(index.read_text("utf-8")):
                saved = self.saved_at(item["url"])
                if saved.is_file():
                    page = TextPage(**json.loads(saved.read_text("utf-8")))
                    found.append((Entry(**item), page))
        return found

    async def _open(self, site: LoreSite, url: str, wait: int = LOAD_MS) -> Page:
        self.site(url)
        if reason := await self.robots.refused(url):
            raise SourceRejected(reason)
        if self._page is None:
            self._runtime = await async_playwright().start()
            self._browser = await self._runtime.chromium.launch(channel="chrome", headless=True)
            context = await self._browser.new_context(accept_downloads=False)
            await context.route("**/*", self._skip_media)
            self._page = await context.new_page()
        try:
            reply = await self._page.goto(url, wait_until="domcontentloaded")
            if reply is not None and reply.status >= 400:
                # The site is refusing; nothing further is asked of it.
                raise SystemExit(f"{url} refused ({reply.status}); stopping")
            await self._page.wait_for_function(
                "() => (document.querySelector('main')?.innerText.length || 0) > 80",
                timeout=wait,
            )
        except PlaywrightError:
            shown = await self._page.inner_text("body")
            # A short page is the only kind that can be a check standing in the way.
            if len(shown) < 2_000 and bot_check(shown, await self._page.content()):
                raise SystemExit(f"{url} shows a bot check; stopping") from None
            raise SourceRejected("source_has_no_usable_text") from None
        await asyncio.sleep(self.pause)
        # A redirect elsewhere is not followed into use.
        self.site(self._page.url)
        if site.unreleased:
            value: Any = await self._page.evaluate(
                "key => localStorage.getItem(key)", site.unreleased.key
            )
            if value not in (None, site.unreleased.off):
                raise SystemExit(f"unreleased content is not off on {site.address}; stopping")
        return self._page

    @staticmethod
    async def _skip_media(route: Route) -> None:
        if route.request.resource_type in {"image", "media", "font"}:
            await route.abort()
        else:
            await route.continue_()

    @staticmethod
    async def _text(page: Page) -> str:
        return str(await page.evaluate("() => document.querySelector('main').innerText"))

    async def _listed(self, site: LoreSite, url: str) -> list[tuple[str, str]]:
        """Titles and addresses on one list page, scrolled to its end."""
        page = await self._open(site, url)
        seen: dict[str, str] = {}
        for step in range(MAX_SCROLLS):
            links = await page.eval_on_selector_all(
                "main a[href]",
                "els => els.map(a => [a.href, a.innerText || a.getAttribute('title') || "
                "a.querySelector('img')?.alt || ''])",
            )
            for href, text in links:
                if not re.search(site.links, href):
                    continue
                slug = href.rstrip("/").split("/")[-1]
                name = " ".join(text.split()) or ("" if slug.isdigit() else slug)
                seen[href] = name or seen.get(href, "")
            before = await page.evaluate("() => window.scrollY")
            await page.mouse.wheel(0, 900)
            await asyncio.sleep(0.4)
            if await page.evaluate("() => window.scrollY") == before and step > 3:
                break
        return [(href, name) for href, name in seen.items() if name]
