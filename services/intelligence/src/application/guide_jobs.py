"""One background job per guide. Saved as it goes, so a stopped one can be resumed."""

import asyncio
import hashlib
import json
import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated, Literal, Protocol

from pydantic import Field

from src.application.art_director import ArtDirection
from src.application.guide import Guide, Kind
from src.application.guide_research import short_title
from src.application.illustration import StoryArt
from src.application.research_contracts import StructuredModel
from src.application.story_jobs import KEPT_MESSAGES, JobError, slug_of

logger = logging.getLogger(__name__)

KEY = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"


class GuideRequest(StructuredModel):
    kind: Kind
    story: str = Field(min_length=2, max_length=180)
    subject: str = Field(default="", max_length=120)
    wikipedia_title: str = Field(default="", max_length=250)
    # A Wikipedia page to start from, when the name alone does not find the story.
    link: str = Field(default="", pattern=r"^(https://(en|ja|zh)\.wikipedia\.org/wiki/\S+)?$")
    # Other pages the reader chose, having checked that their terms allow it.
    links: list[Annotated[str, Field(pattern=r"^https://\S+$", max_length=1000)]] = Field(
        default_factory=list, max_length=6
    )
    # The reader agreed to reading Wikipedia and sending its text to the cloud models.
    approved: bool


class GuideJob(StructuredModel):
    key: str = Field(pattern=KEY)
    request: GuideRequest
    title: str
    state: Literal["building", "ready", "failed", "interrupted"]
    messages: list[str] = Field(default_factory=list)
    error: str = ""
    # Something the reader should know about a finished page.
    notice: str = ""
    updated: str = ""


class GuideStore(Protocol):
    def load(self, key: str) -> GuideJob | None: ...

    def save(self, job: GuideJob) -> None: ...

    def every(self) -> list[GuideJob]: ...

    def guide(self, key: str) -> Guide | None: ...

    def keep(self, key: str, guide: Guide) -> None: ...

    def theme(self, story: str) -> ArtDirection | None: ...

    def keep_theme(self, story: str, theme: ArtDirection) -> None: ...

    def art(self, story: str) -> StoryArt | None: ...

    def keep_art(self, story: str, art: StoryArt) -> None: ...


class GuideMaker(Protocol):
    async def make(self, request: GuideRequest, report: Callable[[str], None]) -> Guide: ...

    async def illustrate(self, story: str, report: Callable[[str], None]) -> StoryArt | None: ...

    async def look(
        self, guide: Guide, art: StoryArt | None, report: Callable[[str], None]
    ) -> ArtDirection | None: ...


# A rewrite that loses a section, or keeps less than this share of the words, is not kept.
KEPT_SHARE = 0.6


def _length(guide: Guide) -> int:
    text = [p.text for s in guide.sections for p in s.paragraphs]
    return sum(len(t.split()) for t in [*text, *(m.text for m in guide.cast)])


def _weaker(guide: Guide, earlier: Guide) -> str:
    """How a rewrite is clearly worse than the page it would replace, or nothing."""
    written = {s.heading for s in guide.sections if s.paragraphs}
    lost = [f"'{s.heading}'" for s in earlier.sections if s.paragraphs and s.heading not in written]
    if earlier.cast and not guide.cast:
        lost.append("the cast")
    if lost:
        return f"lost {', '.join(lost)}"
    if _length(guide) < _length(earlier) * KEPT_SHARE:
        return f"came out much shorter ({_length(guide)} words against {_length(earlier)})"
    return ""


def story_key(story: str) -> str:
    """One name for a story however it was typed, with or without its subtitle."""
    name = slug_of(short_title(story.strip()))[:60].strip("-")
    return name or hashlib.sha256(story.strip().casefold().encode()).hexdigest()[:12]


def guide_key(request: GuideRequest) -> str:
    """The same request always names the same guide."""
    parts = [request.kind, request.story, request.subject]
    # Added pages make a different page; without them the earlier name is kept.
    wanted = json.dumps(
        [p.strip().casefold() for p in parts] + sorted(request.links), ensure_ascii=False
    )
    name = slug_of(f"{request.story} {request.subject or request.kind}")[:60].strip("-")
    return f"{name or request.kind}-{hashlib.sha256(wanted.encode()).hexdigest()[:8]}"


class GuideJobs:
    """Runs one guide at a time, so free model allowances are not spread thin."""

    def __init__(self, store: GuideStore, maker: GuideMaker) -> None:
        self.store, self.maker = store, maker
        self.tasks: dict[str, asyncio.Task[None]] = {}
        self.gate = asyncio.Lock()

    def get(self, key: str) -> GuideJob:
        job = self.store.load(key)
        if job is None:
            raise JobError("No page is recorded under that name")
        task = self.tasks.get(key)
        if job.state == "building" and (task is None or task.done()):
            # The application stopped while this was running.
            job = job.model_copy(update={"state": "interrupted"})
        return job

    def every(self) -> list[GuideJob]:
        return [self.get(job.key) for job in self.store.every()]

    def start(self, request: GuideRequest) -> GuideJob:
        if not request.approved:
            raise JobError("Approve reading Wikipedia and using the cloud models first")
        if request.kind != "summary" and not request.subject.strip():
            raise JobError("Name the arc or character")
        key = guide_key(request)
        if self.store.load(key) is not None:
            job = self.get(key)
            # A finished or running page is not paid for twice.
            if job.state in ("ready", "building"):
                return job
        title = request.subject.strip() or "Summary and cast"
        return self._launch(GuideJob(key=key, request=request, title=title, state="building"))

    def resume(self, key: str) -> GuideJob:
        """Resume a stopped page, or write a finished one again; saved replies are reused."""
        job = self.get(key)
        if job.state == "building":
            raise JobError("That page is already being written")
        fresh = {"state": "building", "error": "", "notice": ""}
        return self._launch(job.model_copy(update=fresh))

    async def _picture(self, story: str, report: Callable[[str], None]) -> None:
        """Find a story's pictures once; every page about it then uses them."""
        if self.store.art(story) is not None:
            return
        try:
            report("Looking for pictures")
            art = await self.maker.illustrate(story, report)
        except Exception as error:
            # A finished page is worth more than its pictures.
            logger.warning("No pictures were found for %s", story, exc_info=error)
            return
        if art is not None:
            self.store.keep_art(story, art)

    async def _dress(self, story: str, guide: Guide, report: Callable[[str], None]) -> None:
        """Choose a story's look once; every page about it then shares it."""
        if self.store.theme(story) is not None:
            return
        try:
            theme = await self.maker.look(guide, self.store.art(story), report)
        except Exception as error:
            # A finished page is worth more than its colours.
            logger.warning("No look was chosen for %s", story, exc_info=error)
            return
        if theme is not None:
            self.store.keep_theme(story, theme)

    def _save(self, job: GuideJob) -> GuideJob:
        job = job.model_copy(update={"updated": datetime.now(UTC).isoformat()})
        self.store.save(job)
        return job

    def _launch(self, job: GuideJob) -> GuideJob:
        job = self._save(job)
        self.tasks[job.key] = asyncio.get_running_loop().create_task(self._run(job))
        return job

    async def _run(self, job: GuideJob) -> None:
        def report(message: str) -> None:
            nonlocal job
            messages = [*job.messages, message.strip()[:300]][-KEPT_MESSAGES:]
            job = self._save(job.model_copy(update={"messages": messages}))

        try:
            if self.gate.locked():
                report("Waiting for another page to finish")
            async with self.gate:
                guide = await self.maker.make(job.request, report)
                earlier = self.store.guide(job.key)
                if earlier and (worse := _weaker(guide, earlier)):
                    notice = f"The new version {worse}, so your earlier page was kept."
                    job = job.model_copy(update={"notice": notice})
                    guide = earlier
                else:
                    self.store.keep(job.key, guide)
                await self._picture(job.request.story, report)
                await self._dress(job.request.story, guide, report)
                job = self._save(job.model_copy(update={"state": "ready"}))
        except Exception as error:
            logger.warning("Guide build failed for %s", job.key, exc_info=error)
            # Only our own short messages and codes are shown; never provider bodies.
            reason = str(error) if isinstance(error, ValueError) else ""
            code = getattr(error, "code", "") or type(error).__name__
            self._save(job.model_copy(update={"state": "failed", "error": (reason or code)[:300]}))
