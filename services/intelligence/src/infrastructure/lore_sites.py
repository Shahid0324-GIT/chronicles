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
from src.infrastructure.web_search import RobotsPermission

PAUSE = 2.5
MAX_SECTIONS = 7
MAX_SCROLLS = 40
CHALLENGES = ("verify you are human", "checking your browser", "captcha")


class Setting(BaseModel):
    """A switch the site keeps in the browser that must not be on."""

    key: str
    off: str = "off"


class Sections(BaseModel):
    """Pages whose address contains ``match`` hold further sections at ``?parameter=n``."""

    match: str
    parameter: str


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
    sections: Sections | None = None


class LoreSites:
    def __init__(self, sites: list[LoreSite], folder: Path, pause: float = PAUSE) -> None:
        for site in sites:
            if urlsplit(site.address).scheme != "https" or refusal(site.address):
                raise SourceRejected("source_refuses_automated_reading")
        self.sites, self.folder, self.pause = sites, folder, pause
        self.robots = RobotsPermission()
        self._runtime: Playwright | None = None
        self._browser: Browser | None = None
        self._page: Page | None = None

    async def close(self) -> None:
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
        saved = self.folder / "pages" / (hashlib.sha256(entry.url.encode()).hexdigest() + ".json")
        if saved.is_file():
            return TextPage(**json.loads(saved.read_text("utf-8")))
        site = self.site(entry.url)
        texts = [await self._text(await self._open(site, entry.url))]
        if site.sections and site.sections.match in entry.url:
            lines = set(texts[0].split("\n"))
            for number in range(1, MAX_SECTIONS):
                url = f"{entry.url}?{site.sections.parameter}={number}"
                try:
                    text = await self._text(await self._open(site, url))
                except SourceRejected as error:
                    if str(error) != "source_has_no_usable_text":
                        raise
                    break
                # A number past the last section shows a page already seen.
                if text == texts[0] and number > 1 or text == texts[-1]:
                    break
                if set(text.split("\n")) <= lines:
                    continue
                lines |= set(text.split("\n"))
                texts.append(text)
        whole = "\n".join(dict.fromkeys(line for text in texts for line in text.split("\n")))
        page = TextPage(entry.url, whole, date.today().isoformat())
        saved.parent.mkdir(parents=True, exist_ok=True)
        saved.write_text(json.dumps(asdict(page), ensure_ascii=False), "utf-8")
        return page

    async def _open(self, site: LoreSite, url: str) -> Page:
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
                "() => (document.querySelector('main')?.innerText.length || 0) > 150",
                timeout=25_000,
            )
        except PlaywrightError:
            shown = (await self._page.content()).casefold()
            if any(mark in shown for mark in CHALLENGES):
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
            await page.mouse.wheel(0, 1400)
            await asyncio.sleep(0.4)
            if await page.evaluate("() => window.scrollY") == before and step > 3:
                break
        return [(href, name) for href, name in seen.items() if name]
