"""Write a guide's sections from numbered English sources, then check each one.

Passages are first sorted into sections, so each section is written from its own
material. `guide_check` removes sentences the passages do not support, and notes them.
"""

import json
import re
from typing import Literal

from pydantic import Field

from src.application.guide import CastMember, GuideParagraph, GuideSection, GuideSource, Kind
from src.application.guide_check import listing, supported
from src.application.guide_research import CAST, Passage, Report, batches, choose, plain
from src.application.knowledge_presentation import Infer
from src.application.research_contracts import InferenceFailure, StructuredModel

# Characters of passage openings sorted in one call.
SORT_CHARS = 9_000
# Source characters given to one writing call, small enough for the free allowances.
WINDOW = 6_000
MAIN_CAST = 8
SUPPORTING_CAST = 16
CAST_ENTRIES = 45
# Passages of a section left untold before the writer is asked for them.
MISSED = 2
# "(Sources: 3, 4)" or "[Source 3]" written into a paragraph.
INLINE = re.compile(r"\s*[(\[]\s*Sources?\s*:?\s*([\d,;\s]+)[)\]]", re.IGNORECASE)
# The section for what a screen adaptation added; the app's screens mark it by this name.
ADDED_HEADING = "Anime original: how it differs"

# (key, heading, what belongs in it)
OUTLINES: dict[Kind, tuple[tuple[str, str, str], ...]] = {
    "summary": (
        ("premise", "Premise", "the setting and how the story starts"),
        ("story", "The story so far", "what happens, in order"),
    ),
    "arc": (
        ("setup", "How it begins", "the situation and what starts this arc"),
        ("events", "What happens", "the arc's events, in order"),
        ("outcome", "How it ends", "how the arc is resolved and what it changes"),
    ),
    "character": (
        ("overview", "Overview", "who they are and their part in the story, briefly"),
        ("background", "Background", "origin, family and past"),
        ("personality", "Personality", "temperament, beliefs and appearance"),
        ("abilities", "Abilities and powers", "powers, skills, weapons and their limits"),
        ("arcs", "Role in the story, arc by arc", "what they do, naming the arc when given"),
        ("moments", "Moments from the episodes", "what they do in each episode, in order"),
        (
            "relationships",
            "Relationships",
            "their bonds and conflicts with other characters, one character at a time",
        ),
        ("status", "Latest known status", "their situation at the latest point described"),
    ),
}


# Sections that tell events, which each language's pages tell over again.
NARRATIVES: set[tuple[Kind, str]] = {
    ("summary", "story"),
    ("arc", "setup"),
    ("arc", "events"),
    ("arc", "outcome"),
}


class Sorted(StructuredModel):
    key: str
    numbers: list[int] = Field(default_factory=list, max_length=100)


class Sorting(StructuredModel):
    sections: list[Sorted] = Field(default_factory=list, max_length=12)


class DraftParagraph(StructuredModel):
    text: str = Field(max_length=3000)
    sources: list[int] = Field(default_factory=list, max_length=60)


class SectionDraft(StructuredModel):
    paragraphs: list[DraftParagraph] = Field(default_factory=list, max_length=20)


class DraftMember(StructuredModel):
    number: int
    name: str = Field(max_length=100)
    role: str = Field(max_length=20)
    description: str = Field(max_length=600)


class CastDraft(StructuredModel):
    members: list[DraftMember] = Field(default_factory=list, max_length=60)


async def sort_sources(
    about: str, kind: Kind, sources: list[GuideSource], infer: Infer
) -> dict[str, list[GuideSource]]:
    # Episode summaries are told in episode order in a section of their own, so they
    # are never shuffled among chapter-by-chapter accounts.
    episodes = [s for s in sources if kind == "character" and "Episode" in s.heading]
    sources = [s for s in sources if s not in episodes]
    outline = [part for part in OUTLINES[kind] if part[0] != "moments"]
    keys = {key for key, _heading, _covers in outline}
    placed: dict[str, dict[int, GuideSource]] = {key: {} for key in keys}
    openings = [f"{s.heading[:100]} {s.text[:500]}" for s in sources]
    for positions in batches(openings, SORT_CHARS):
        batch = [sources[i] for i in positions]
        known = {s.number: s for s in batch}
        reply = Sorting.model_validate(
            await infer(
                f"Sort these numbered passages into the sections of a page about {about}. "
                "Put a passage in every section it has material for, or in none. Sections: "
                + "; ".join(f'"{key}" = {covers}' for key, _heading, covers in outline)
                + '.\nReturn only JSON: {"sections":[{"key":"","numbers":[1]}]}\n'
                + json.dumps(listing(batch, 500), ensure_ascii=False),
                Sorting,
                "presentation",
            )
        )
        for group in reply.sections:
            if group.key in keys:
                for number in group.numbers:
                    if number in known:
                        placed[group.key][number] = known[number]
    ordered = {key: [found[n] for n in sorted(found)] for key, found in placed.items()}
    if kind == "character":
        ordered["moments"] = episodes
    return ordered


def one_telling(sources: list[GuideSource]) -> list[GuideSource]:
    """The fullest language's passages, so a story is not told once per language."""
    told: dict[str, int] = {}
    for source in sources:
        told[source.language] = told.get(source.language, 0) + len(source.text)
    if not told:
        return []
    fullest = max(told, key=lambda language: told[language])
    return [s for s in sources if s.language == fullest]


async def later_passages(
    about: str, told: list[GuideSource], sources: list[GuideSource], infer: Infer
) -> list[GuideSource]:
    """Passages in other languages about events after the fullest telling stops."""
    others = [s for s in sources if told and s.language != told[0].language]
    if not others:
        return []
    chosen = await choose(
        f"A page about {about} tells events in order and stops with these passages: "
        + json.dumps(listing(told[-2:], 900), ensure_ascii=False)
        + " From the numbered passages below, pick only those about events that happen "
        "after that point. Pick none that retell earlier events.",
        [f"[{s.heading[:100]}] {s.text[:500]}" for s in others],
        infer,
        40,
    )
    return [others[i] for i in sorted(chosen)]


def _windows(sources: list[GuideSource]) -> list[list[GuideSource]]:
    windows: list[list[GuideSource]] = []
    size = WINDOW
    for source in sources:
        if size + len(source.text) > WINDOW:
            windows.append([])
            size = 0
        windows[-1].append(source)
        size += len(source.text)
    return windows


async def write_part(
    about: str,
    heading: str,
    covers: str,
    window: list[GuideSource],
    earlier: list[GuideParagraph] | None,
    infer: Infer,
    extra: str = "",
) -> tuple[list[GuideParagraph], list[str]]:
    """Checked paragraphs from one window of passages, with notes on what was left out.

    ``earlier`` is the page so far, which is not to be told again; ``None`` allows it.
    """
    offered = {s.number for s in window}
    request: dict[str, object] = {"sources": listing(window)}
    if earlier is not None:
        request = {"already_written": " ".join(p.text for p in earlier)[-2500:], **request}
    draft = SectionDraft.model_validate(
        await infer(
            f"Write the '{heading}' section of a page about {about}. It covers "
            f"{covers}, and nothing that belongs elsewhere on the page. Write "
            "clear connected prose in English, in your own words, with as much "
            "concrete detail as the sources give and none that they do not: add no "
            "description, reason, result, number or title of your own, and when a "
            "source only says that something is learned or discussed, do not say what "
            "it was. Name people as the sources name them. Every paragraph lists the "
            "source numbers it uses. Return no paragraphs when the sources say nothing "
            "on this."
            + (
                ""
                if earlier is None
                else " Do not retell what is already written elsewhere on the page."
            )
            + extra
            + '\nReturn only JSON: {"paragraphs":[{"text":"","sources":[1]}]}\n'
            + json.dumps(request, ensure_ascii=False),
            SectionDraft,
            "presentation",
        )
    )
    drafted, uncited = [], []
    for paragraph in draft.paragraphs:
        # Some replies name their sources inside the text instead of, or as well as, apart.
        named = [
            int(n) for found in INLINE.findall(paragraph.text) for n in re.findall(r"\d+", found)
        ]
        text = INLINE.sub("", paragraph.text).strip()
        cites = [n for n in dict.fromkeys([*paragraph.sources, *named]) if n in offered][:20]
        if cites and text:
            drafted.append(GuideParagraph(text=text, cites=cites))
        elif text:
            uncited.append(text)
    checked = await supported(drafted, window, infer)
    notes = [f"Removed as unsupported: {s}" for s in checked.removed]
    # The new wording is on the page; the note keeps what the draft had said.
    notes += [f"Reworded to match the sources. The draft said: {s}" for s, _now in checked.reworded]
    notes += [f"Left out, no source given: {s[:120]}" for s in uncited]
    return checked.paragraphs, notes


async def tell_missed(
    about: str,
    covers: dict[str, str],
    sections: list[GuideSection],
    given: dict[str, list[GuideSource]],
    infer: Infer,
    say: Report,
) -> list[str]:
    """Write a section once more when its writer passed over part of it.

    A writer given many passages may stop partway, leaving a hole in the story. Writing
    the whole section again puts what was skipped where it happens; the version that
    covers more is kept.
    """
    notes: list[str] = []
    for position, section in enumerate(sections):
        elsewhere = {
            n
            for other in sections
            if other is not section
            for p in other.paragraphs
            for n in p.cites
        }
        mine = [s for s in given.get(section.heading, []) if s.number not in elsewhere]
        numbers = {s.number for s in mine}
        told = numbers & {n for p in section.paragraphs for n in p.cites}
        if len(numbers - told) < MISSED:
            continue
        say(f"  writing '{section.heading}' again, to cover what it passed over")
        written: list[GuideParagraph] = []
        more: list[str] = []
        try:
            for window in _windows(mine):
                earlier = [p for s in sections[:position] for p in s.paragraphs] + written
                kept, noted = await write_part(
                    about,
                    section.heading,
                    covers[section.heading],
                    window,
                    earlier,
                    infer,
                    " All of these passages belong to this section: tell what every one "
                    "of them says, in order, leaving none out. Join events that follow "
                    "one another, in at most 8 paragraphs.",
                )
                written += kept
                more += noted
        except InferenceFailure as error:
            # The first version is worth more than no page.
            say(f"  kept the first version of '{section.heading}' ({error.code})")
            written = []
        covered = numbers & {n for p in written for n in p.cites}
        if len(covered) > len(told):
            section.paragraphs, told = written[:60], covered
            notes += more
        if left := [s for s in mine if s.number not in told]:
            notes.append(
                f"Not told in '{section.heading}': " + "; ".join(s.heading[:40] for s in left[:8])
            )
    return notes


async def write_added(
    about: str,
    added: list[GuideSource],
    original: list[GuideSource],
    infer: Infer,
    say: Report,
) -> tuple[list[GuideSection], list[str]]:
    """What the adaptation added, kept apart from the story and marked as such."""
    say(f"  writing '{ADDED_HEADING}'")
    # The writer and the checker both see which is which, in each passage's heading.
    labelled = [
        s.model_copy(update={"heading": f"{label} | {s.heading}"[:300]})
        for label, group in (
            ("Added by the adaptation, not in the original work", added),
            ("The original work", original),
        )
        for s in group
    ]
    kept, notes = await write_part(
        about,
        ADDED_HEADING,
        "what the screen adaptation added that the work it adapts does not have, and how "
        "the two differ",
        labelled,
        None,
        infer,
        " Each source's heading says whether it tells what the adaptation added or the "
        "original work. First say what is added, and in which episodes. Then say how the "
        "original work goes at that point, only as its sources tell it. Never guess what "
        "the original leaves out.",
    )
    return ([GuideSection(heading=ADDED_HEADING, paragraphs=kept[:60])] if kept else []), notes


async def write_sections(
    about: str,
    kind: Kind,
    sources: list[GuideSource],
    infer: Infer,
    say: Report,
) -> tuple[list[GuideSection], list[str]]:
    say("  sorting passages into sections")
    placed = await sort_sources(about, kind, sources, infer)
    notes: list[str] = []
    sections: list[GuideSection] = []
    # The passages each section that tells events was written from.
    events: dict[str, list[GuideSource]] = {}
    for key, heading, covers in OUTLINES[kind]:
        written: list[GuideParagraph] = []
        if key == "status" and placed.get("arcs"):
            # The latest events show where a character stands; general passages do not.
            placed[key] = placed["arcs"][-2:]
        chosen = one_telling(placed[key]) if (kind, key) in NARRATIVES else placed[key]
        if (kind, key) == ("summary", "story"):
            # Another language may carry the story further than the fullest one does.
            chosen = [*chosen, *await later_passages(about, chosen, placed[key], infer)]
        windows = _windows(chosen)
        for count, window in enumerate(windows, 1):
            say(f"  writing '{heading}' {count} of {len(windows)}")
            # A status restates the latest events, which the page has usually told already.
            earlier = (
                None if key == "status" else [p for s in sections for p in s.paragraphs] + written
            )
            kept, more = await write_part(about, heading, covers, window, earlier, infer)
            written += kept
            notes += more
        if written or key != "moments":
            sections.append(GuideSection(heading=heading, paragraphs=written[:60]))
        if (kind, key) in NARRATIVES:
            events[heading] = chosen
    covers_by_heading = {heading: covers for _key, heading, covers in OUTLINES[kind]}
    notes += await tell_missed(about, covers_by_heading, sections, events, infer, say)
    return sections, notes


def cast_entries(pages_passages: list[Passage]) -> list[Passage]:
    """The fullest paragraph of each entry on the best list of characters, English first.

    An entry often opens with voice credits, so the longest paragraph describes best.
    """
    ordered = sorted(pages_passages, key=lambda p: p.article.language != "en")
    entries: dict[tuple[str, ...], Passage] = {}
    chosen = ""
    for passage in ordered:
        title = passage.article.title.casefold()
        if not any(word in title for word in CAST) or len(passage.block.path) < 2:
            continue
        chosen = chosen or passage.article.url
        if passage.article.url == chosen and len(passage.block.text) > 40:
            held = entries.get(passage.block.path)
            if held is None or len(passage.block.text) > len(held.block.text):
                entries[passage.block.path] = passage
    return list(entries.values())[:CAST_ENTRIES]


async def write_cast(story: str, sources: list[GuideSource], infer: Infer) -> list[CastMember]:
    if not sources:
        return []
    known = {s.number: s for s in sources}
    draft = CastDraft.model_validate(
        await infer(
            f"These are entries from a list of the characters of '{story}'. Pick up to "
            f'{MAIN_CAST} "main" and {SUPPORTING_CAST} "supporting" characters. For each, '
            "give the entry's number, the character's English name, and one or two "
            "sentences saying who they are, using only that entry.\n"
            'Return only JSON: {"members":[{"number":1,"name":"","role":"main",'
            '"description":""}]}\n' + json.dumps(listing(sources, 600), ensure_ascii=False),
            CastDraft,
            "presentation",
        )
    )
    members: dict[str, CastMember] = {}
    for member in draft.members:
        source = known.get(member.number)
        name, text = member.name.strip(), member.description.strip()
        if source is None or not name or not text:
            continue
        # The name must be on the entry it is credited to.
        entry = plain(source.heading + source.text)
        if not any(plain(word) in entry for word in name.split() if len(plain(word)) > 1):
            continue
        role: Literal["main", "supporting"] = (
            "main" if member.role.casefold() == "main" else "supporting"
        )
        members.setdefault(
            plain(name),
            CastMember(name=name, role=role, text=text, cites=[member.number]),
        )
    ranked = sorted(members.values(), key=lambda m: m.role != "main")
    main = [m for m in ranked if m.role == "main"][:MAIN_CAST]
    others = [m for m in ranked if m.role != "main"][:SUPPORTING_CAST]
    return [*main, *others]
