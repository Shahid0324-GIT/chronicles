"""The illustrator: find a story's pictures and match them to its people.

Pictures are shown from the site that hosts them, with a link back to it; no picture is
copied or sent to a model. A model only picks which listed work is the story, and a
portrait is used only when the names clearly match.
"""

import json
import re
from collections.abc import Callable
from typing import Literal, Protocol

from pydantic import Field

from src.application.knowledge_presentation import Infer
from src.application.research import SourceRejected
from src.application.research_contracts import InferenceFailure, StructuredModel

Report = Callable[[str], None]
# The only hosts a page may load pictures from.
PICTURES = r"^https://(s4\.anilist\.co|(upload|thumb)\.wikimedia\.org)/\S+$"
PAGES = r"^https://(anilist\.co|(en|ja|zh|commons)\.(wikipedia|wikimedia)\.org)/\S+$"


class Picture(StructuredModel):
    url: str = Field(pattern=PICTURES, max_length=600)
    # Where the picture and its terms are shown.
    page: str = Field(pattern=PAGES, max_length=600)
    credit: Literal["AniList", "Wikipedia"]


class Figure(StructuredModel):
    names: list[str] = Field(min_length=1, max_length=12)
    picture: Picture


class StoryArt(StructuredModel):
    cover: Picture | None = None
    banner: Picture | None = None
    colour: str = Field(default="", pattern=r"^(#[0-9a-fA-F]{6})?$")
    genres: list[str] = Field(default_factory=list, max_length=20)
    # Wide artwork from the story's other seasons and volumes, for between sections.
    scenes: list[Picture] = Field(default_factory=list, max_length=8)
    figures: list[Figure] = Field(default_factory=list, max_length=200)


class Illustrated(StructuredModel):
    """The lead picture of one article a page was written from."""

    title: str = Field(max_length=300)
    picture: Picture


class Mention(StructuredModel):
    """Someone named in a paragraph, pictured beside it."""

    name: str
    picture: Picture


class Look(StructuredModel):
    """The pictures one page shows."""

    cover: Picture | None = None
    banner: Picture | None = None
    subject: Picture | None = None
    cast: dict[str, Picture] = Field(default_factory=dict)
    scenes: list[Picture] = Field(default_factory=list)
    # Keyed "<section heading>:<paragraph number>".
    inline: dict[str, list[Mention]] = Field(default_factory=dict)


class Work(StructuredModel):
    """One listing a picture service returned for a story's name."""

    id: int
    titles: list[str]
    about: str
    cover: Picture | None = None
    banner: Picture | None = None
    colour: str = ""
    genres: list[str] = Field(default_factory=list)


class Gallery(Protocol):
    async def works(self, story: str) -> list[Work]: ...

    async def figures(self, work: int) -> list[Figure]: ...


class Choice(StructuredModel):
    number: int = 0


def _words(name: str) -> list[str]:
    """A name's words, without initials and punctuation."""
    return [w for w in re.split(r"[^\w]+", name.casefold()) if len(w) > 1]


def _plain(title: str) -> str:
    return "".join(c for c in title.casefold() if c.isalnum())


async def _pick(story: str, works: list[Work], infer: Infer) -> Work | None:
    """The listing that is this story: by title when plain, otherwise a model chooses."""
    wanted = _plain(story)
    for work in works:
        if any(_plain(title) == wanted for title in work.titles):
            return work
    try:
        reply = Choice.model_validate(
            await infer(
                f"Which numbered listing is the story '{story}' itself, preferring its "
                "main series over spin-offs? Answer 0 if none is that story.\n"
                'Return only JSON: {"number":0}\n'
                + json.dumps(
                    {
                        str(n): f"{' / '.join(w.titles)[:200]} ({w.about})"
                        for n, w in enumerate(works, 1)
                    },
                    ensure_ascii=False,
                ),
                Choice,
                "presentation",
            )
        )
    except InferenceFailure:
        return None
    return works[reply.number - 1] if 0 < reply.number <= len(works) else None


async def illustrate(story: str, gallery: Gallery, infer: Infer, say: Report) -> StoryArt | None:
    """The story's cover, banner and portraits, or nothing when it is not listed."""
    try:
        works = await gallery.works(story)
        if not works:
            say("  no pictures are listed for this story")
            return None
        work = await _pick(story, works, infer)
        if work is None:
            say("  none of the listed works is clearly this story")
            return None
        figures = await gallery.figures(work.id)
    except SourceRejected as error:
        say(f"  pictures could not be fetched: {error}")
        return None
    say(f"  found a cover and {len(figures)} portraits")
    # A sequel or spin-off often carries the wide banner the first work lacks.
    banner = work.banner or next((w.banner for w in works if w.banner), None)
    # Only works that carry the story's name, so no other story's art slips in.
    scenes = [
        w.banner
        for w in works
        if w.banner
        and w.banner != banner
        and any(_plain(story) in _plain(title) for title in w.titles)
    ]
    return StoryArt(
        scenes=scenes[:8],
        cover=work.cover,
        banner=banner,
        colour=work.colour,
        genres=work.genres[:20],
        figures=figures,
    )


def portrait(art: StoryArt, name: str) -> Picture | None:
    """The picture of the one character this name clearly means."""
    wanted = _words(name)
    if not wanted:
        return None
    exact: list[Picture] = []
    partial: list[Picture] = []
    first: list[Picture] = []
    for figure in art.figures:
        spellings = [_words(n) for n in figure.names]
        spellings = [s for s in spellings if s]
        if any(sorted(s) == sorted(wanted) for s in spellings):
            exact.append(figure.picture)
        elif any(
            s[0] == wanted[0] and (set(s) <= set(wanted) or set(wanted) <= set(s))
            for s in spellings
        ):
            partial.append(figure.picture)
        elif any(s[0] == wanted[0] and len(wanted[0]) >= 4 for s in spellings):
            # Family names are romanised many ways; a shared first name counts if unique.
            first.append(figure.picture)
    if exact:
        return exact[0]
    for found in (partial, first):
        if found:
            return found[0] if len(found) == 1 else None
    return None


# Words that are also names, but name nobody on their own.
COMMON = {"the", "all", "old", "man", "young", "new", "one", "lord", "lady", "king", "queen"}
COMMON |= {"sir", "doctor", "captain", "master", "big", "great", "little", "first", "black"}


def _spoken(art: StoryArt) -> list[tuple[Figure, list[str]]]:
    """Each figure with the ways a sentence would name them, and them alone."""
    heads = [figure.names[0].split() for figure in art.figures]
    shared: dict[str, int] = {}
    for words in heads:
        for word in set(words):
            shared[word] = shared.get(word, 0) + 1
    named = []
    for figure, words in zip(art.figures, heads, strict=True):
        ways = {" ".join(words), " ".join(reversed(words))} if len(words) > 1 else set()
        ways |= {
            word
            for word in words
            if len(word) >= (3 if len(words) == 1 else 4)
            and shared[word] == 1
            and word.casefold() not in COMMON
        }
        named.append((figure, sorted(ways, key=len, reverse=True)))
    return named


def mentions(
    art: StoryArt, paragraphs: list[tuple[str, str]], skip: Picture | None = None
) -> dict[str, list[Mention]]:
    """Each person pictured once, beside the first paragraph that names them."""
    waiting = [(f, ways) for f, ways in _spoken(art) if ways and f.picture != skip]
    found: dict[str, list[Mention]] = {}
    total = 0
    for key, text in paragraphs:
        here = []
        for figure, ways in waiting:
            places = [
                match.start()
                for way in ways
                if (match := re.search(rf"(?<!\w){re.escape(way)}(?!\w)", text))
            ]
            if places:
                here.append((min(places), figure, ways))
        chosen = sorted(here, key=lambda h: h[0])[:2]
        if chosen and total < 14:
            found[key] = [Mention(name=f.names[0], picture=f.picture) for _at, f, _w in chosen]
            total += len(chosen)
            taken = [f for _at, f, _w in chosen]
            waiting = [(f, ways) for f, ways in waiting if f not in taken]
    return found


def look(
    art: StoryArt | None,
    pictures: list[Illustrated],
    story: str,
    subject: str,
    cast: list[str],
    paragraphs: list[tuple[str, str]] | None = None,
) -> Look:
    """What a page shows: AniList's pictures first, then the articles' own."""
    own = {_plain(p.title): p.picture for p in pictures}
    shown = Look(
        cover=(art.cover if art else None) or own.get(_plain(story)),
        banner=art.banner if art else None,
    )
    if subject:
        shown.subject = portrait(art, subject) if art else None
        if shown.subject is None:
            wanted = _words(subject)
            shown.subject = next(
                (
                    p.picture
                    for p in pictures
                    if wanted
                    and set(wanted) <= set(_words(p.title))
                    and _plain(p.title) != _plain(story)
                ),
                None,
            )
    for name in cast:
        found = portrait(art, name) if art else None
        if found:
            shown.cast[name] = found
    if art:
        shown.scenes = art.scenes
        shown.inline = mentions(art, paragraphs or [], shown.subject)
    return shown
