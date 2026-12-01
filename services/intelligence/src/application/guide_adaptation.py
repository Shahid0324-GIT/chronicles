"""Keep what an adaptation added apart from the story it adapts.

Nothing is judged from outside knowledge: a story counts as added only when a page lists
it under a heading that says so, with the episodes that tell it. The last episodes before
such a story often lead into it, so their sentences are checked against it.
"""

import json
import re
from dataclasses import dataclass

from pydantic import Field

from src.application.guide import Article, Block, Encyclopedia
from src.application.guide_check import sentences
from src.application.guide_research import (
    PLOT,
    PLOT_MORE,
    Passage,
    Report,
    plain,
    short_title,
    under,
)
from src.application.knowledge_presentation import Infer
from src.application.research import SourceRejected
from src.application.research_contracts import StructuredModel

# The bracketed words that mark a page as the story's screen adaptation.
ADAPTATION = ("アニメ", "動畫", "动画", "anime")
# Headings that say the stories under them are not in the work being adapted.
ADDED_BY = (
    "アニメオリジナル",
    "原創動畫",
    "原创动画",
    "動畫原創",
    "动画原创",
    "anime-original",
    "anime original",
    "filler",
)
# "第196話 - 第206話", "第196—206集" or "Episodes 196-206".
EPISODES = re.compile(
    r"第\s*(\d+)\s*[話话集]?\s*[-－–—~〜～至]\s*第?\s*(\d+)\s*[話话集]"
    r"|episodes?\s*(\d+)\s*[-–—~]\s*(\d+)",
    re.IGNORECASE,
)
ENTRY = re.compile(r"Episode\s+(\d+)")
# Episodes before an added story whose sentences may already belong to it.
EDGE = 2
# Paragraphs of an added story that are read, which say what it is.
TOLD = 3
# Words of a quote, in characters, below which it shows nothing.
QUOTE = 8


@dataclass(frozen=True)
class AddedStory:
    """A story the adaptation added, and the episodes that tell it."""

    first: int
    last: int
    passages: list[Passage]


@dataclass(frozen=True)
class Separated:
    told: list[Passage]
    # What the adaptation added: sentences of the arc's episodes, then the added stories.
    added: list[Passage]
    # How the adapted work tells the same stretch and goes on from it.
    original: list[Passage]


class Found(StructuredModel):
    number: int
    quote: str = Field(default="", max_length=900)


class Findings(StructuredModel):
    found: list[Found] = Field(default_factory=list, max_length=40)


async def adaptation_pages(
    encyclopedia: Encyclopedia, pages: list[Article], say: Report
) -> list[Article]:
    """Each language's page about the story's adaptation, when its own pages link one."""
    wanted: dict[str, str] = {}
    for article in pages:
        name = plain(short_title(article.title))
        for title, _text in article.links:
            bracket = re.fullmatch(r"(.+?)\s*[(（](.+?)[)）]", title)
            if (
                bracket
                and plain(bracket[1]) == name
                and any(word in bracket[2].casefold() for word in ADAPTATION)
            ):
                wanted.setdefault(article.language, title)
    found = []
    for language, title in wanted.items():
        try:
            article = await encyclopedia.read(encyclopedia.address(language, title))
        except SourceRejected as error:
            say(f"  could not read a page: {error}")
            continue
        say(f"  read the page about the adaptation: {article.title}")
        found.append(article)
    return found


def added_stories(pages: list[Article]) -> list[AddedStory]:
    """Stories a page lists as the adaptation's own, with their episodes."""
    listed: dict[tuple[str, tuple[str, ...]], tuple[int, int, list[Passage]]] = {}
    for article in pages:
        for block in article.blocks:
            if not under(block, ADDED_BY):
                continue
            span = next((m for part in block.path if (m := EPISODES.search(part))), None)
            if span is None:
                continue
            first, last = (int(n) for n in span.groups() if n is not None)
            entry = listed.setdefault((article.url, block.path), (first, last, []))
            entry[2].append(Passage(article, block))
    return [AddedStory(*entry) for entry in listed.values() if entry[0] <= entry[1]]


def _episode(passage: Passage) -> int | None:
    found = ENTRY.match(passage.block.path[-1]) if passage.block.path else None
    return int(found[1]) if found else None


def _with(passage: Passage, text: list[str]) -> Passage:
    return Passage(passage.article, Block(passage.block.path, " ".join(text)))


async def _leading_in(
    story: str, episodes: list[Passage], added: list[AddedStory], infer: Infer
) -> dict[int, set[int]]:
    """For each episode, the sentences that already tell one of the added stories."""
    numbered: dict[int, tuple[int, int, str]] = {}
    for position, passage in enumerate(episodes):
        for index, sentence in enumerate(sentences(passage.block.text)):
            numbered[len(numbered) + 1] = (position, index, sentence)
    texts = [p.block.text for entry in added for p in entry.passages[:TOLD]]
    reply = Findings.model_validate(
        await infer(
            f"The adaptation of '{story}' added a story that the original work does not "
            "have, told in these passages: "
            + json.dumps(texts, ensure_ascii=False)
            + " Below are numbered sentences from the episodes just before it. Pick only "
            "the sentences that already tell something belonging to that added story, "
            "such as how the characters come into it. For each, copy the words of the "
            "passages above that show it, exactly as written there. Most sentences "
            "belong to the original story; pick none of those.\n"
            'Return only JSON: {"found":[{"number":1,"quote":""}]}\n'
            + json.dumps({str(n): s for n, (_p, _i, s) in numbered.items()}, ensure_ascii=False),
            Findings,
            "verification",
        )
    )
    shown = [plain(text) for text in texts]
    picked: dict[int, set[int]] = {}
    for item in reply.found:
        words = plain(item.quote)
        # The words have to be in the added story, or nothing shows the link.
        if item.number in numbered and len(words) >= QUOTE and any(words in t for t in shown):
            position, index, _sentence = numbered[item.number]
            picked.setdefault(position, set()).add(index)
    return picked


def _original_telling(chosen: list[Passage], pages: list[Article]) -> list[Passage]:
    """The adapted work's own account of the chosen stretch, and what it tells next."""
    found: list[Passage] = []
    for article in pages:
        mine = [p for p in chosen if p.article.url == article.url and _episode(p) is None]
        if not mine or article.language == "en":
            continue
        taken = [article.blocks.index(p.block) for p in mine if p.block in article.blocks]
        if not taken:
            continue
        found += mine
        paths = {p.block.path for p in mine}
        for block in article.blocks[max(taken) + 1 :]:
            if under(block, PLOT + PLOT_MORE) and block.path not in paths:
                if not under(block, ADDED_BY):
                    found.append(Passage(article, block))
                break
    return found


async def separate_added(
    chosen: list[Passage],
    pages: list[Article],
    others: list[Article],
    story: str,
    infer: Infer,
    say: Report,
) -> Separated:
    """The arc without what its adaptation added, and that material on its own."""
    numbers = [n for p in chosen if (n := _episode(p)) is not None]
    nothing = Separated(chosen, [], [])
    if not numbers:
        return nothing
    # A story that starts right after the arc is the one its last episodes lead into.
    near = [
        s
        for s in added_stories([*pages, *others])
        if s.first <= max(numbers) + 1 and s.last >= min(numbers)
    ]
    if not near:
        return nothing
    say("  separating what the adaptation added")
    inside = [
        p
        for p in chosen
        if (n := _episode(p)) is not None and any(s.first <= n <= s.last for s in near)
    ]
    edge = [
        p
        for p in chosen
        if p not in inside
        and (n := _episode(p)) is not None
        and any(s.first - EDGE <= n < s.first for s in near)
    ]
    leading = await _leading_in(story, edge, near, infer) if edge else {}
    kept: list[Passage] = []
    extra: list[Passage] = []
    for passage in chosen:
        if passage in inside:
            extra.append(passage)
        elif passage in edge and (picked := leading.get(edge.index(passage))):
            parts = sentences(passage.block.text)
            extra.append(_with(passage, [s for i, s in enumerate(parts) if i in picked]))
            if rest := [s for i, s in enumerate(parts) if i not in picked]:
                kept.append(_with(passage, rest))
        else:
            kept.append(passage)
    # A story the arc only borders on is worth telling only if the arc leads into it.
    if not extra:
        return nothing
    extra += [p for s in near for p in s.passages[:TOLD]]
    return Separated(kept, extra, _original_telling(chosen, pages))
