"""Find the Wikipedia passages a guide needs and put them into English.

A model only chooses among numbered titles and labels taken from the pages themselves.
"""

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from itertools import pairwise

from pydantic import Field

from src.application.guide import (
    ADDED,
    LANGUAGES,
    Article,
    Block,
    Encyclopedia,
    GuideSource,
    Kind,
    PageReader,
)
from src.application.knowledge_presentation import Infer
from src.application.research import SourceRejected
from src.application.research_contracts import StructuredModel

Report = Callable[[str], None]
# Source characters read per language, which bounds the free model calls a guide costs.
# A plot is cut from its end, so each limit has to hold a whole long plot section.
BUDGET = {"en": 40_000, "ja": 12_000, "zh": 10_000, ADDED: 18_000}
BATCH = 2_200
PAGES = 4
# Characters of choices offered in one call, so each fits a small free allowance.
CHOICE_CHARS = 9_000
# A character's story is spread over season and episode pages, so more are read.
CHARACTER_PAGES = 7
# Words of a name that are too ordinary to find that person by.
ORDINARY = {"the", "all", "for", "one", "old", "man", "young", "great", "king", "lord"}
ORDINARY |= {"lady", "captain", "doctor", "master", "sir", "queen", "first", "black"}
CANDIDATES = 90
LABELS = 600
PLOT = ("premise", "plot", "synopsis", "story", "あらすじ", "ストーリー", "物語", "故事", "劇情")
PLOT_MORE = ("剧情", "情节", "情節", "内容", "內容", "overview", "summary")
CAST = ("character", "登場人物", "キャラクター", "角色", "人物")
# Headings of side stories, which are not part of the main story's summary.
ASIDES = ("side stor", "spin-off", "spinoff", "gaiden", "外伝", "番外", "外傳", "外传")


class Picks(StructuredModel):
    numbers: list[int] = Field(default_factory=list, max_length=200)


class Translation(StructuredModel):
    number: int
    english: str = Field(max_length=8000)


class Translations(StructuredModel):
    items: list[Translation] = Field(default_factory=list, max_length=60)


@dataclass(frozen=True)
class Passage:
    article: Article
    block: Block


def plain(value: str) -> str:
    return "".join(c for c in value.casefold() if c.isalnum())


def _under(block: Block, words: Sequence[str]) -> bool:
    return any(word in part.casefold() for part in block.path for word in words)


def short_title(title: str) -> str:
    """A title without its subtitle or bracketed note, as related pages repeat it."""
    return re.split(r"\s+[(\-−–—]", title)[0].strip()


async def main_page(encyclopedia: Encyclopedia, story: str, title: str, link: str) -> Article:
    """The story's own page, refused unless it names the story."""
    if link:
        article = await encyclopedia.read(link)
        if article.language != "en" and "en" in article.languages:
            article = await encyclopedia.read(article.languages["en"])
        return article
    for name in dict.fromkeys(n.strip() for n in (title, story) if n.strip()):
        try:
            article = await encyclopedia.read(encyclopedia.address("en", name))
        except SourceRejected:
            continue
        opening = plain(article.title + " ".join(b.text for b in article.blocks[:3]))
        words = [plain(w) for w in re.split(r"\W+", story) if len(plain(w)) > 2]
        if plain(story) in opening or (words and all(w in opening for w in words)):
            return article
    raise ValueError(f"No Wikipedia page was found for '{story}'; paste its link instead")


def batches(texts: list[str], size: int) -> list[list[int]]:
    """Positions grouped in order, each group holding about ``size`` characters."""
    groups: list[list[int]] = []
    held = size
    for position, text in enumerate(texts):
        if held + len(text) > size:
            groups.append([])
            held = 0
        groups[-1].append(position)
        held += len(text)
    return groups


async def choose(question: str, options: list[str], infer: Infer, limit: int) -> list[int]:
    """Positions of the options a model picked, ignoring numbers that were not offered.

    A long list is offered in several calls.
    """
    chosen: list[int] = []
    for group in batches(options, CHOICE_CHARS):
        offered = {str(n): options[i] for n, i in enumerate(group, 1)}
        picks = Picks.model_validate(
            await infer(
                question + '\nReturn only JSON: {"numbers":[1]}. Use only the numbers listed; '
                "return an empty list when none fit.\n" + json.dumps(offered, ensure_ascii=False),
                Picks,
                "presentation",
            )
        )
        chosen += [group[n - 1] for n in dict.fromkeys(picks.numbers) if 0 < n <= len(group)]
    return chosen[:limit]


# Words that say what sort of arc it is, and do not name it.
ARC_KINDS = {"arc", "saga", "chapter", "season", "part", "volume", "quest", "story", "the"}
# A named arc told in fewer passages than this is probably on a page not yet read.
ENOUGH_MENTIONS = 4
SOUGHT = 24
# An episode's own entry, as against a list headed "Episodes".
EPISODE = re.compile(r"Episode\b")
# Unchosen episodes between two chosen ones that are taken as part of the arc.
EPISODE_GAP = 3
# Episodes asked about after the last chosen one, and how many times over.
LOOK_AHEAD = 12
LOOKS = 3


def arc_words(subject: str) -> list[str]:
    """The words that name an arc; none for a numbered one such as \"Arc 3\"."""
    words = re.findall(r"[^\W\d]+", subject.casefold())
    return [w for w in words if len(w) > 2 and w not in ARC_KINDS]


def _mentions(article: Article, words: list[str]) -> int:
    """Episode and plot passages on a page that name the arc."""
    return sum(
        (any("Episode" in part for part in b.path) or _under(b, PLOT + PLOT_MORE))
        and any(w in f"{' '.join(b.path)} {b.text}".casefold() for w in words)
        for b in article.blocks
    )


async def _seek_arc(
    encyclopedia: Encyclopedia,
    main: Article,
    found: list[Article],
    subject: str,
    say: Report,
) -> None:
    """When the chosen pages barely name the arc, read season pages until one does."""
    words = arc_words(subject)
    if sum(_mentions(a, words) for a in found) >= ENOUGH_MENTIONS:
        return
    say("  looking through the season pages for this arc")
    read = {a.title for a in found}
    titles = dict.fromkeys(
        title
        for article in [main, *found]
        for title, _text in article.links
        if "season" in title.casefold()
        and plain(short_title(main.title)) in plain(title)
        and title not in read
    )
    for title in list(titles)[:SOUGHT]:
        try:
            article = await encyclopedia.read(encyclopedia.address(main.language, title))
        except SourceRejected:
            continue
        if _mentions(article, words) >= ENOUGH_MENTIONS:
            found.append(article)
            say(f"  read {LANGUAGES[article.language]} page: {article.title}")
            return


async def related_pages(
    encyclopedia: Encyclopedia,
    main: Article,
    kind: Kind,
    story: str,
    subject: str,
    infer: Infer,
    say: Report,
) -> list[Article]:
    """The main page, the pages it links that fit the request, and other languages."""
    short = plain(short_title(main.title))
    wanted = [plain(w) for w in subject.split() if len(plain(w)) > 2]
    candidates = [
        (title, text)
        for title, text in main.links
        if title != main.title
        and (short in plain(title) or any(w in plain(title + text) for w in wanted))
    ][:CANDIDATES]
    purpose = {
        "summary": "its list of characters and the pages that summarise its plot",
        "character": f"the character {subject}: their own page, the list of characters, "
        "and the season or episode-list pages that tell what happens to them",
        "arc": f"the arc '{subject}': season, episode-list or plot pages that cover it",
    }[kind]
    limit = CHARACTER_PAGES if kind == "character" else PAGES
    chosen = await choose(
        f"Pick up to {limit} Wikipedia pages about the story '{story}' needed for {purpose}. "
        "Leave out games, music, merchandise, comedy shorts and spin-offs, and pages "
        "about other stories.",
        [title for title, _text in candidates],
        infer,
        limit,
    )
    found = [main]

    async def add(url: str) -> Article | None:
        try:
            article = await encyclopedia.read(url)
        except SourceRejected as error:
            say(f"  could not read a page: {error}")
            return None
        if article.url not in {a.url for a in found}:
            found.append(article)
            say(f"  read {LANGUAGES[article.language]} page: {article.title}")
        return article

    say(f"  read English page: {main.title}")
    for index in chosen:
        await add(encyclopedia.address(main.language, candidates[index][0]))
    if kind == "arc" and arc_words(subject):
        await _seek_arc(encyclopedia, main, found, subject, say)
    # A list page may link the language that the main page does not, and the reverse.
    languages: dict[str, str] = {}
    for article in found:
        for code, url in article.languages.items():
            if code != "en" and short_title(article.title) == short_title(main.title):
                languages.setdefault(code, url)
    # The English list of characters links its own counterparts, whatever they are called.
    lists_elsewhere = [
        url
        for article in found
        if article.language == "en" and any(w in article.title.casefold() for w in CAST)
        for code, url in article.languages.items()
        if code != "en"
    ]
    if kind != "arc":
        for url in lists_elsewhere:
            await add(url)
    for url in languages.values():
        other = await add(url)
        if other is None or kind == "arc":
            continue
        base = plain(short_title(other.title))
        lists = [
            title
            for title, _text in other.links
            if plain(title).startswith(base) and any(word in title.casefold() for word in CAST)
        ]
        listed = any(
            a.language == other.language and any(w in a.title.casefold() for w in CAST)
            for a in found
        )
        if lists and not listed:
            await add(encyclopedia.address(other.language, lists[0]))
    return found


def _within_budget(passages: list[Passage], say: Report) -> list[Passage]:
    used: dict[str, int] = {}
    kept: list[Passage] = []
    for passage in passages:
        language = passage.article.language
        size = len(passage.block.text)
        if used.get(language, 0) + size <= BUDGET[language]:
            used[language] = used.get(language, 0) + size
            kept.append(passage)
    if len(kept) < len(passages):
        say(f"  left out {len(passages) - len(kept)} passages to stay within free limits")
    return kept


def mentions_name(text: str, subject: str) -> bool:
    """Whether a passage names this person, by their full name or a telling part."""
    words = re.findall(r"\w+", subject.casefold())
    telling = [w for w in words if len(w) >= 3 and w not in ORDINARY]
    found = set(re.findall(r"\w+", text.casefold()))
    return plain(subject) in plain(text) or any(w in found for w in telling)


async def select_character(
    pages: list[Article], story: str, subject: str, infer: Infer, say: Report
) -> list[Passage]:
    wanted = [plain(w) for w in subject.split() if len(plain(w)) > 2] or [plain(subject)]
    own = [a for a in pages if any(w in plain(a.title) for w in wanted)]
    # Each list of characters is searched on its own, so a long one is never cut off
    # by the headings of other pages. Episode headings name no character entry.
    groups: dict[str, dict[tuple[int, str], str]] = {}
    for number, article in enumerate(pages):
        listing = any(word in article.title.casefold() for word in CAST)
        group = groups.setdefault(article.url if listing else "", {})
        for block in article.blocks:
            if block.path and not any("Episode" in part for part in block.path):
                above = block.path[-2] if len(block.path) > 1 else ""
                group.setdefault(
                    (number, block.path[-1]),
                    f"{block.path[-1][:70]} | under {above[:30]} | {article.language}",
                )
    names: set[tuple[int, str]] = set()
    for group in groups.values():
        keys = list(group)[:LABELS]
        chosen = await choose(
            f"These are headings and entry names from Wikipedia pages about '{story}'. Pick "
            f"every one that is the entry of the character '{subject}', in any language. Do "
            "not pick other characters, even relatives or namesakes.",
            [group[k] for k in keys],
            infer,
            12,
        )
        names |= {keys[i] for i in chosen}
    entries = [
        Passage(article, block)
        for number, article in enumerate(pages)
        for block in article.blocks
        if any((number, part) in names for part in block.path)
    ]
    # Their own page follows the concentrated list entries, so both fit the budget.
    taken = {(p.article.url, p.block) for p in entries}
    entries += [Passage(a, b) for a in own for b in a.blocks if (a.url, b) not in taken]
    if not entries:
        raise ValueError(f"Wikipedia has no entry for '{subject}' on the pages that were read")
    # Then every episode summary that names them, which tells what they actually do.
    taken = {(p.article.url, p.block) for p in entries}
    # Season pages tell the main series, in order; other episode lists are often
    # side shorts, so they are used only when there are no season pages.
    seasons = sorted((a for a in pages if "season" in a.title.casefold()), key=lambda a: a.title)
    entries += [
        Passage(a, b)
        for a in seasons or pages
        for b in a.blocks
        if (a.url, b) not in taken
        and any("Episode" in part for part in b.path)
        and mentions_name(b.text, subject)
    ]
    return _within_budget(entries, say)


def select_summary(pages: list[Article], say: Report) -> list[Passage]:
    main = {a.url for a in pages if short_title(a.title) == a.title}
    found = [
        Passage(article, block)
        for article in pages
        for block in article.blocks
        if (_under(block, PLOT + PLOT_MORE) and not _under(block, ASIDES))
        or (not block.path and article.url in main)
    ]
    if not found:
        raise ValueError("The pages that were read hold no story summary")
    return _within_budget(found, say)


Heading = tuple[str, tuple[str, ...]]


def _described(passage: Passage) -> str:
    """One heading and the opening of what is under it, as offered to a model."""
    return (
        f"{passage.article.title[:50]} | {' / '.join(passage.block.path)[:90]} | "
        f"{passage.block.text[:160]}"
    )


def _episode_lists(groups: dict[Heading, list[Passage]]) -> list[list[Heading]]:
    """Episode entries that follow one another on a page, in their order."""
    lists: dict[Heading, list[Heading]] = {}
    for url, path in groups:
        if path and EPISODE.match(path[-1]):
            lists.setdefault((url, path[:-1]), []).append((url, path))
    return list(lists.values())


async def _whole_arc(
    groups: dict[Heading, list[Passage]],
    chosen: set[Heading],
    story: str,
    subject: str,
    infer: Infer,
) -> set[Heading]:
    """The chosen headings, plus episodes of the arc that a long question passed over.

    An arc's episodes run together, so a short gap between two chosen ones is filled,
    and what follows the last one is asked about on its own, where it cannot be lost
    among other pages' headings.
    """
    found = set(chosen)
    for episodes in _episode_lists(groups):
        picked = [i for i, key in enumerate(episodes) if key in chosen]
        if not picked:
            continue
        for before, after in pairwise(picked):
            if after - before - 1 <= EPISODE_GAP:
                found.update(episodes[before + 1 : after])
        end = picked[-1]
        for _look in range(LOOKS):
            following = episodes[end + 1 : end + 1 + LOOK_AHEAD]
            if not following:
                break
            told = [key for key in episodes[: end + 1] if key in found][-3:]
            later = await choose(
                f"These episodes of '{story}' belong to the arc the reader calls "
                f"'{subject}': "
                + json.dumps([_described(groups[k][0]) for k in told], ensure_ascii=False)
                + " The numbered episodes below come straight after them. Pick every one "
                "that still tells this arc, including how it ends. Pick none that begins "
                "or belongs to another arc.",
                [_described(groups[k][0]) for k in following],
                infer,
                LOOK_AHEAD,
            )
            # The arc runs on from where it stopped; a pick far beyond that is a stray.
            reach = -1
            for position in sorted(later):
                if position - reach <= EPISODE_GAP + 1:
                    reach = position
            found.update(following[: reach + 1])
            # Only an arc that reaches the last one offered can go on past it.
            if reach < len(following) - 1:
                break
            end += len(following)
    return found


async def select_arc(
    pages: list[Article], story: str, subject: str, infer: Infer, say: Report
) -> list[Passage]:
    told = [
        Passage(article, block)
        for article in pages
        for block in article.blocks
        if _under(block, PLOT + PLOT_MORE) or any("Episode" in part for part in block.path)
    ]
    # One option per heading, so a long section is chosen as a whole.
    groups: dict[tuple[str, tuple[str, ...]], list[Passage]] = {}
    for passage in told:
        groups.setdefault((passage.article.url, passage.block.path), []).append(passage)
    keys = list(groups)
    words = arc_words(subject)
    if len(keys) > 250 and words:
        # Too many to offer: pages that name the arc come first.
        named = {a.url for a in pages if _mentions(a, words)}
        keys.sort(key=lambda k: k[0] not in named)
    offered = keys[:250]
    chosen = await choose(
        f"These are plot passages and episode summaries about '{story}'. Pick every one "
        f"that tells part of the arc the reader calls '{subject}', in story order, and "
        "none from other arcs.",
        [_described(groups[k][0]) for k in offered],
        infer,
        200,
    )
    picked = await _whole_arc(groups, {offered[i] for i in chosen}, story, subject, infer)
    found = [passage for key in keys if key in picked for passage in groups[key]]
    if not found:
        raise ValueError(f"No passages about '{subject}' were found on the pages that were read")
    return _within_budget(found, say)


def glossary(pages: list[Article]) -> list[str]:
    """English entry names, so translations spell names the way the English pages do."""
    names: dict[str, None] = {}
    for article in pages:
        if article.language == "en":
            for block in article.blocks:
                if len(block.path) > 1 and "Episode" not in block.path[-1]:
                    name = re.split(r"\s*[(（]", block.path[-1])[0].strip()
                    if 1 < len(name) <= 40:
                        names.setdefault(name)
    return list(names)[:90]


async def added_passages(
    reader: PageReader, links: list[str], kind: Kind, subject: str, say: Report
) -> tuple[list[Passage], list[str]]:
    """Paragraphs from the reader's own pages; for a character, those naming them."""
    found: list[Passage] = []
    notes: list[str] = []
    for link in links:
        try:
            article = await reader.read(link)
        except SourceRejected as error:
            say(f"  could not read an added page: {error}")
            notes.append(f"Could not read {link}: {error}")
            continue
        say(f"  read your page: {article.title}")
        used = [
            Passage(article, block)
            for block in article.blocks
            if kind != "character" or mentions_name(block.text, subject)
        ]
        if not used:
            notes.append(f"Nothing about {subject} was found on {link}")
        found += used
    return _within_budget(found, say), notes


def _numbers(text: str) -> set[str]:
    # Single digits are often rightly written as words, so only longer ones are checked.
    return set(re.findall(r"\d{2,}", text))


async def translate(
    passages: list[Passage], names: list[str], translator: Infer, say: Report
) -> tuple[list[GuideSource], list[str]]:
    """Numbered English sources in the order given, with anything doubtful noted."""
    english: dict[int, str] = {}
    notes: list[str] = []
    for language in ("ja", "zh"):
        waiting = [(i, p) for i, p in enumerate(passages) if p.article.language == language]
        batches: list[list[tuple[int, Passage]]] = []
        size = BATCH
        for index, passage in waiting:
            length = len(passage.block.text)
            if size + length > BATCH:
                batches.append([])
                size = 0
            batches[-1].append((index, passage))
            size += length
        # Each batch is asked for once more, in halves, if the reply misses passages.
        queue = [(batch, False) for batch in batches]
        while queue:
            batch, second = queue.pop(0)
            say(
                f"  translating {LANGUAGES[language]}: {len(batch)} passages"
                + (" again" if second else f", {len(queue)} groups after this")
            )
            reply = Translations.model_validate(
                await translator(
                    f"Translate each numbered {LANGUAGES[language]} passage into plain "
                    "English. The heading shows what it is about; translate the passage only. "
                    + (
                        "An earlier reply left these out or cut them short; translate every "
                        "one in full. "
                        if second
                        else ""
                    )
                    + "Spell names as in this list when they match: "
                    + json.dumps(names, ensure_ascii=False)
                    + '\nReturn only JSON: {"items":[{"number":1,"english":""}]}\n'
                    + json.dumps(
                        {
                            str(n): {
                                "heading": " / ".join(p.block.path)[:200],
                                "passage": p.block.text,
                            }
                            for n, (_i, p) in enumerate(batch, 1)
                        },
                        ensure_ascii=False,
                    ),
                    Translations,
                    "presentation",
                )
            )
            done = {item.number: item.english.strip() for item in reply.items}
            missed: list[tuple[int, Passage]] = []
            for n, (index, passage) in enumerate(batch, 1):
                text = done.get(n, "")
                original = passage.block.text
                # English runs longer than Japanese or Chinese, so a short reply is a cut one.
                if len(text) < len(original) * 0.8:
                    missed.append((index, passage))
                    continue
                english[index] = text
                if lost := _numbers(original) - _numbers(text):
                    notes.append(f"Check numbers {sorted(lost)} in: {text[:90]}")
            if missed and not second:
                half = (len(missed) + 1) // 2
                queue += [(missed[i : i + half], True) for i in range(0, len(missed), half)]
            else:
                notes += [
                    f"Dropped a {LANGUAGES[language]} passage that was not fully "
                    f"translated: {p.block.text[:60]}"
                    for _i, p in missed
                ]
    sources: list[GuideSource] = []
    for index, passage in enumerate(passages):
        article = passage.article
        translated = article.language != "en"
        if translated and index not in english:
            continue
        sources.append(
            GuideSource(
                number=len(sources) + 1,
                title=article.title[:300],
                url=article.url,
                language=article.language,
                heading=" / ".join(passage.block.path)[:300],
                text=english[index] if translated else passage.block.text,
                original=passage.block.text if translated else "",
                licence=article.licence[:300],
                revision=article.revision[:60],
            )
        )
    return sources, notes
