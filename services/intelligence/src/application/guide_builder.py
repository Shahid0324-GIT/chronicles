"""From a classified request to a finished guide: read, translate, write, check."""

from src.application.guide import Encyclopedia, Guide, GuideSource, Kind, PageReader
from src.application.guide_adaptation import Separated, adaptation_pages, separate_added
from src.application.guide_research import (
    Passage,
    Report,
    added_passages,
    glossary,
    main_page,
    related_pages,
    select_arc,
    select_character,
    select_summary,
    translate,
)
from src.application.guide_writer import cast_entries, write_added, write_cast, write_sections
from src.application.illustration import Illustrated, Picture
from src.application.knowledge_presentation import Infer


def title_for(kind: Kind, story: str, subject: str) -> str:
    return f"{story}: summary and cast" if kind == "summary" else f"{subject} · {story}"


def _numbered(sources: list[GuideSource], after: int) -> list[GuideSource]:
    """The same sources, numbered on from ``after``."""
    return [s.model_copy(update={"number": after + i}) for i, s in enumerate(sources, 1)]


async def build_guide(
    kind: Kind,
    story: str,
    subject: str,
    wikipedia_title: str,
    link: str,
    encyclopedia: Encyclopedia,
    infer: Infer,
    translator: Infer,
    say: Report,
    links: list[str] | None = None,
    reader: PageReader | None = None,
) -> Guide:
    say("Finding the Wikipedia pages")
    main = await main_page(encyclopedia, story, wikipedia_title, link)
    pages = await related_pages(encyclopedia, main, kind, story, subject, infer, say)

    say("Choosing the passages")
    passages: list[Passage]
    apart: Separated | None = None
    if kind == "character":
        passages = await select_character(pages, story, subject, infer, say)
    elif kind == "arc":
        passages = await select_arc(pages, story, subject, infer, say)
        others = await adaptation_pages(encyclopedia, pages, say)
        apart = await separate_added(passages, pages, others, story, infer, say)
        passages = apart.told
    else:
        passages = select_summary(pages, say)
    unread: list[str] = []
    if links and reader:
        added, unread = await added_passages(reader, links, kind, subject, say)
        passages = [*passages, *added]
    names = glossary(pages)
    sources, notes = await translate(passages, names, translator, say)
    notes = [*unread, *notes]

    about = {
        "summary": f"the story '{story}'",
        "arc": f"the arc '{subject}' of '{story}'",
        "character": f"the character {subject} from '{story}'",
    }[kind]
    say("Writing the page")
    sections, more = await write_sections(about, kind, sources, infer, say)
    notes += more

    if apart and apart.added:
        # Passages already read for the story itself keep their number.
        read = {s.original: s for s in sources if s.original}
        unseen = [p for p in apart.original if p.block.text not in read]
        added_sources, added_notes = await translate(apart.added, names, translator, say)
        later, later_notes = await translate(unseen, names, translator, say)
        added_sources = _numbered(added_sources, len(sources))
        later = _numbered(later, len(sources) + len(added_sources))
        before = [read[p.block.text] for p in apart.original if p.block.text in read]
        section, more = await write_added(about, added_sources, [*before, *later], infer, say)
        sections += section
        sources += [*added_sources, *later]
        notes += [*added_notes, *later_notes, *more]

    cast = []
    if kind == "summary":
        everyone = [Passage(a, b) for a in pages for b in a.blocks]
        listed, cast_notes = await translate(cast_entries(everyone), names, translator, say)
        offset = len(sources)
        entries: list[GuideSource] = [
            s.model_copy(update={"number": s.number + offset}) for s in listed
        ]
        say("  choosing the cast")
        cast = await write_cast(story, entries, infer)
        sources += entries
        notes += cast_notes

    if not any(s.paragraphs for s in sections) and not cast:
        raise ValueError("Nothing could be written from the pages that were read")
    cited = {n for s in sections for p in s.paragraphs for n in p.cites}
    cited |= {n for member in cast for n in member.cites}
    pictures = []
    for article in pages:
        if article.image:
            try:
                picture = Picture(url=article.image[0], page=article.image[1], credit="Wikipedia")
            except ValueError:
                continue
            pictures.append(Illustrated(title=article.title[:300], picture=picture))
    return Guide(
        pictures=pictures[:20],
        kind=kind,
        story=story,
        subject=subject,
        title=title_for(kind, story, subject),
        sections=sections,
        cast=cast,
        sources=[s for s in sources if s.number in cited],
        notes=list(dict.fromkeys(n[:400] for n in notes))[:200],
    )
