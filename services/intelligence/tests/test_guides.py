"""Search and guide pages, with an invented story, a fake encyclopedia and fake models."""

import json
import re
from pathlib import Path
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel

from src.application.art_director import (
    ArtDirection,
    colours,
    direct,
    fallback_direction,
)
from src.application.guide import (
    Article,
    Block,
    Guide,
    GuideParagraph,
    GuideSection,
    GuideSource,
)
from src.application.guide_adaptation import adaptation_pages, added_stories, separate_added
from src.application.guide_builder import build_guide
from src.application.guide_check import brings_in, proven, sentences, supported
from src.application.guide_jobs import GuideRequest, guide_key, story_key
from src.application.guide_research import (
    Passage,
    added_passages,
    arc_words,
    choose,
    main_page,
    mentions_name,
    related_pages,
    select_arc,
    select_character,
    translate,
)
from src.application.guide_writer import (
    ADDED_HEADING,
    cast_entries,
    later_passages,
    one_telling,
    write_sections,
)
from src.application.illustration import (
    Figure,
    Picture,
    StoryArt,
    Work,
    illustrate,
    look,
    mentions,
    portrait,
)
from src.application.research import SourceRejected
from src.application.research_contracts import InferenceFailure, Task
from src.application.researcher import Found, research
from src.application.search_intent import understand
from src.infrastructure.anilist import AniList
from src.infrastructure.config.settings import Settings
from src.infrastructure.guide_service import Guides
from src.infrastructure.web_pages import WebPages, page_text
from src.infrastructure.web_search import GroqSearch, results_of
from src.infrastructure.wikipedia import Wikipedia, parse_article
from src.main import create_app

LICENCE = "https://creativecommons.org/licenses/by-sa/4.0/"
HTML = """<html><head><link rel="canonical" href="https://en.wikipedia.org/wiki/Lantern_Marsh">
<script>{"wgRevisionId":42}</script></head><body>
<h1 id="firstHeading">Lantern Marsh</h1>
<a class="interlanguage-link-target" hreflang="zh"
 href="https://zh.wikipedia.org/wiki/Lantern">zh</a>
<div class="mw-parser-output">
<p>Lantern Marsh is an invented story.<sup class="reference">[1]</sup></p>
<div class="mw-heading"><h2>Characters</h2></div>
<dl><dt>Wren Alder</dt><dd>A ferry keeper who keeps the last lamp.
<ul><li>She cannot swim.</li></ul></dd></dl>
<p><a href="/wiki/Wren_Alder" title="Wren Alder">Wren</a>
<a href="https://en.wikipedia.org/wiki/Lamp_(Lantern_Marsh)" title="Lamp (Lantern Marsh)">lamp</a>
<a href="/wiki/File:x.png" title="File:x.png">file</a>
<a href="https://elsewhere.example/wiki/Y" title="Y">elsewhere</a></p>
<table><tr class="module-episode-list-row"><th>1</th><td class="summary">"The Fog"</td></tr>
<tr><td class="description">Wren rows into the fog.</td></tr></table>
<table><tr><td><p>A box of figures.</p></td></tr></table>
<div class="mw-heading"><h2>References</h2></div><ul><li>Some book.</li></ul>
</div><footer><a href="https://creativecommons.org/licenses/by-sa/4.0/">licence</a></footer>
</body></html>"""


def test_parser_keeps_headings_terms_and_episodes_and_drops_the_rest() -> None:
    article = parse_article(HTML, "https://en.wikipedia.org/wiki/Lantern_Marsh", "en")
    read = {block.path: block.text for block in article.blocks}
    assert read[()] == "Lantern Marsh is an invented story."
    assert read[("Characters", "Wren Alder")] in (
        "A ferry keeper who keeps the last lamp.",
        "She cannot swim.",
    )
    assert [b.text for b in article.blocks if b.path == ("Characters", "Wren Alder")] == [
        "A ferry keeper who keeps the last lamp.",
        "She cannot swim.",
    ]
    assert read[("Characters", 'Episode 1: "The Fog"')] == "Wren rows into the fog."
    assert not any("figures" in text or "Some book" in text for text in read.values())
    assert [title for title, _text in article.links] == ["Wren Alder", "Lamp (Lantern Marsh)"]
    assert article.languages == {"zh": "https://zh.wikipedia.org/wiki/Lantern"}
    assert article.revision == "42"


@pytest.mark.asyncio
async def test_reader_refuses_other_sites() -> None:
    for url in ("https://elsewhere.example/wiki/Y", "https://en.wikipedia.org/w/api.php"):
        with pytest.raises(SourceRejected):
            await Wikipedia().read(url)


def article(title: str, language: str = "en", **values: Any) -> Article:
    return Article(
        title=title,
        url=f"https://{language}.wikipedia.org/wiki/{title.replace(' ', '_')}",
        language=language,
        licence=LICENCE,
        revision="1",
        **values,
    )


MAIN = article(
    "Lantern Marsh",
    blocks=[
        Block((), "Lantern Marsh is an invented story about a ferry keeper."),
        Block(("Plot",), "Wren Alder rows into the fog to find the missing lamp."),
    ],
    links=[("List of Lantern Marsh characters", "characters")],
    languages={"zh": "https://zh.wikipedia.org/wiki/灯泽"},
)
CAST_PAGE = article(
    "List of Lantern Marsh characters",
    blocks=[
        Block(("Main", "Wren Alder"), "A ferry keeper who keeps the last lamp burning at night."),
        Block(("Main", "Tobin Reed"), "A reed cutter who owes the ferry keeper an old favour."),
    ],
)
CHINESE = article(
    "灯泽",
    "zh",
    blocks=[Block(("故事",), "雷恩在雾中划船寻找失踪的灯。第2章她找到了它。")],
)


class Shelf:
    def __init__(self) -> None:
        self.pages = {a.url: a for a in (MAIN, CAST_PAGE, CHINESE)}

    def address(self, language: str, title: str) -> str:
        return f"https://{language}.wikipedia.org/wiki/{title.replace(' ', '_')}"

    async def read(self, url: str) -> Article:
        if url not in self.pages:
            raise SourceRejected("source_http_404")
        return self.pages[url]


def data_of(prompt: str) -> Any:
    return json.loads(prompt[prompt.rindex("\n") + 1 :])


async def model(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
    name = schema.__name__
    if name == "Picks":
        offered = data_of(prompt)
        wanted = [n for n, text in offered.items() if "Wren" in text or "characters" in text]
        return schema.model_validate({"numbers": [*map(int, wanted), 999]})
    if name == "Translations":
        items = [
            {"number": int(n), "english": "Wren rowed through the fog and found it. Chapter 2."}
            for n in data_of(prompt)
        ]
        return schema.model_validate({"items": items})
    if name == "Sorting":
        numbers = [int(n) for n in data_of(prompt)]
        key = "premise" if '"premise"' in prompt else "overview"
        return schema.model_validate({"sections": [{"key": key, "numbers": numbers}]})
    if name == "SectionDraft":
        first = int(next(iter(data_of(prompt)["sources"])))
        text = "Wren keeps the lamp. Wren can fly."
        return schema.model_validate(
            {
                "paragraphs": [
                    {"text": text, "sources": [first, 500]},
                    {"text": "Nobody knows why.", "sources": [500]},
                ]
            }
        )
    if name == "Verdicts":
        assert task == "verification"
        return schema.model_validate(
            {"verdicts": [{"number": 1, "supported": True}, {"number": 2, "supported": False}]}
        )
    if name == "Proofs":
        return schema.model_validate({"proofs": [{"number": 2, "quote": ""}]})
    if name == "CastDraft":
        numbers = list(data_of(prompt))
        return schema.model_validate(
            {
                "members": [
                    {
                        "number": int(numbers[0]),
                        "name": "Wren Alder",
                        "role": "main",
                        "description": "The ferry keeper.",
                    },
                    {
                        "number": int(numbers[0]),
                        "name": "Invented Person",
                        "role": "main",
                        "description": "Not on the entry.",
                    },
                ]
            }
        )
    if name in ("Review", "Breakdown", "Rewrites"):
        return schema.model_validate({})
    raise AssertionError(name)


async def build(kind: Any, subject: str = "") -> Guide:
    return await build_guide(
        kind, "Lantern Marsh", subject, "Lantern Marsh", "", Shelf(), model, model, lambda _m: None
    )


@pytest.mark.asyncio
async def test_summary_has_cited_sections_cast_and_translated_originals() -> None:
    guide = await build("summary")
    premise, story = guide.sections
    assert [p.text for p in premise.paragraphs] == ["Wren keeps the lamp."]
    assert story.paragraphs == []
    assert [m.name for m in guide.cast] == ["Wren Alder"]
    numbers = {s.number for s in guide.sources}
    assert all(set(p.cites) <= numbers for p in premise.paragraphs)
    assert set(guide.cast[0].cites) <= numbers
    assert any(note.startswith("Removed as unsupported: Wren can fly") for note in guide.notes)
    assert any(note.startswith("Left out, no source given") for note in guide.notes)


@pytest.mark.asyncio
async def test_character_guide_reads_only_their_entry() -> None:
    guide = await build("character", "Wren Alder")
    assert guide.title == "Wren Alder · Lantern Marsh"
    assert {s.heading for s in guide.sources} == {"Main / Wren Alder"}
    assert [s.heading for s in guide.sections][0] == "Overview"


@pytest.mark.asyncio
async def test_only_a_status_may_restate_earlier_events() -> None:
    asked: dict[str, str] = {}

    async def writer(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        if schema.__name__ == "Sorting":
            return schema.model_validate({"sections": [{"key": "arcs", "numbers": [1]}]})
        if schema.__name__ == "SectionDraft":
            asked[prompt.split("'")[1]] = prompt
        return await model(prompt, schema, task)

    source = GuideSource(
        number=1,
        title="Lantern Marsh",
        url="https://en.wikipedia.org/wiki/Lantern_Marsh",
        language="en",
        text="Wren keeps the lamp.",
    )
    await write_sections("Wren", "character", [source], writer, lambda _m: None)
    arcs = asked["Role in the story, arc by arc"]
    assert "Do not retell" in arcs and "already_written" in arcs
    status = asked["Latest known status"]
    assert "Do not retell" not in status and "already_written" not in status


@pytest.mark.asyncio
async def test_translation_keeps_the_original_and_drops_cut_replies() -> None:
    passages = [Passage(CHINESE, CHINESE.blocks[0]), Passage(MAIN, MAIN.blocks[0])]
    sources, notes = await translate(passages, [], model, lambda _m: None)
    assert sources[0].original == CHINESE.blocks[0].text
    assert sources[0].text.startswith("Wren rowed")
    assert (sources[1].original, sources[1].number) == ("", 2)
    assert notes == []

    async def cut(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        return schema.model_validate({"items": [{"number": 1, "english": "Wren"}]})

    sources, notes = await translate(passages, [], cut, lambda _m: None)
    assert [s.language for s in sources] == ["en"]
    assert "not fully translated" in notes[0]

    asked: list[str] = []

    async def late(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        asked.append(prompt)
        if len(asked) == 1:
            return schema.model_validate({"items": []})
        return await model(prompt, schema, task)

    sources, notes = await translate(passages, [], late, lambda _m: None)
    assert [s.language for s in sources] == ["zh", "en"]
    assert (len(asked), notes) == (2, [])
    assert asked[0] != asked[1]


@pytest.mark.asyncio
async def test_a_page_that_does_not_name_the_story_is_refused() -> None:
    with pytest.raises(ValueError, match="paste its link"):
        await main_page(Shelf(), "Glass Orchard", "Lantern Marsh", "")


def test_cast_comes_from_one_list_of_characters() -> None:
    passages = [Passage(a, b) for a in (MAIN, CAST_PAGE) for b in a.blocks]
    assert [p.block.path[-1] for p in cast_entries(passages)] == ["Wren Alder", "Tobin Reed"]


def test_cast_entry_uses_its_description_not_its_voice_credits() -> None:
    credits = "Voiced by: a performer with a long name (English)"
    described = "A ferry keeper who keeps the last lamp of the marsh burning through every night."
    page = article(
        "List of Lantern Marsh characters",
        blocks=[Block(("Main", "Wren"), credits), Block(("Main", "Wren"), described)],
    )
    assert [p.block.text for p in cast_entries([Passage(page, b) for b in page.blocks])] == [
        described
    ]


def test_a_name_in_its_own_list_owns_the_paragraphs_after_it() -> None:
    body = HTML.replace(
        '<div class="mw-heading"><h2>References</h2></div>',
        '<div class="mw-heading"><h2>Main</h2></div><dl><dt>Tobin Reed</dt></dl>'
        "<ul><li>Voiced by someone.</li></ul><p>A reed cutter.</p>"
        '<div class="mw-heading"><h2>Places</h2></div><p>The marsh.</p>',
    )
    body = body.replace(
        '<div class="mw-heading"><h2>Places</h2></div>',
        "<p><b>Mara Fen</b> (the reed wife)</p><dl><dd>Voiced by another.</dd></dl>"
        '<p>A net mender.</p><div class="mw-heading"><h2>Places</h2></div>',
    )
    blocks = parse_article(body, "https://en.wikipedia.org/wiki/Lantern_Marsh", "en").blocks
    read = {block.text: block.path for block in blocks}
    assert read["Voiced by another."] == ("Main", "Mara Fen (the reed wife)")
    assert read["A net mender."] == ("Main", "Mara Fen (the reed wife)")
    assert read["A reed cutter."] == ("Main", "Tobin Reed")
    assert read["Voiced by someone."] == ("Main", "Tobin Reed")
    assert read["The marsh."] == ("Places",)


def test_a_description_after_a_credit_line_keeps_its_name() -> None:
    told = "A net mender who knows every channel of the marsh by heart. " * 5
    body = HTML.replace(
        '<div class="mw-heading"><h2>References</h2></div>',
        '<div class="mw-heading"><h2>Rivals</h2></div><dl><dt>Mara Fen</dt>'
        f"<dd>Voiced by another.</dd></dl><p>{told}</p><p>She leaves.</p>"
        '<div class="mw-heading"><h2>Places</h2></div><p>{told}</p>',
    )
    blocks = parse_article(body, "https://en.wikipedia.org/wiki/Lantern_Marsh", "en").blocks
    under = [b.path for b in blocks if b.text.startswith(("A net", "She leaves"))]
    assert under[:2] == [("Rivals", "Mara Fen")] * 2


def test_the_story_is_told_from_one_language() -> None:
    def source(number: int, language: str, text: str) -> GuideSource:
        return GuideSource(
            number=number,
            title="Lantern Marsh",
            url="https://en.wikipedia.org/wiki/Lantern_Marsh",
            language=language,
            text=text,
        )

    sources = [source(1, "en", "Short."), source(2, "ja", "A far longer telling of events.")]
    assert [s.number for s in one_telling(sources)] == [2]
    assert one_telling([]) == []


@pytest.mark.asyncio
async def test_another_language_can_carry_the_story_further() -> None:
    def source(number: int, language: str) -> GuideSource:
        return GuideSource(
            number=number,
            title="Lantern Marsh",
            url="https://en.wikipedia.org/wiki/Lantern_Marsh",
            language=language,
            text=f"Passage {number}.",
        )

    async def last_only(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        assert list(data_of(prompt)) == ["1", "2"]
        return schema.model_validate({"numbers": [2, 7]})

    sources = [source(1, "ja"), source(2, "zh"), source(3, "zh")]
    later = await later_passages("the story", sources[:1], sources, last_only)
    assert [s.number for s in later] == [3]
    assert await later_passages("the story", sources[:1], sources[:1], last_only) == []


@pytest.mark.asyncio
async def test_a_search_naming_no_character_is_unclear() -> None:
    async def vague(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        return schema.model_validate({"kind": "character", "story": "Lantern Marsh"})

    assert (await understand("lantern marsh person", vague)).kind == "unclear"


def test_a_story_has_one_name_with_or_without_its_subtitle() -> None:
    assert story_key("Lantern Marsh − The Long Night") == story_key("Lantern Marsh")
    assert story_key("Lantern Marsh (novel)") == "lantern-marsh"
    assert story_key("灯泽")


class Maker:
    def __init__(self) -> None:
        self.calls = 0
        self.looks = 0

    async def illustrate(self, story: str, report: Any) -> StoryArt:
        return StoryArt(figures=[figure("Wren Alder")])

    async def look(self, guide: Guide, art: Any, report: Any) -> ArtDirection:
        self.looks += 1
        assert art is not None
        return ArtDirection(
            ground="#101030",
            accent="#ffc857",
            second="#6cb8ff",
            style="gothic",
            hero="split",
        )

    async def make(self, request: GuideRequest, report: Any) -> Guide:
        self.calls += 1
        report("reading")
        if self.calls == 1:
            raise InferenceFailure("all_providers_unavailable")
        return await build("summary")


@pytest.mark.asyncio
async def test_guides_are_approved_built_resumed_and_served(tmp_path: Path) -> None:
    app = create_app(Settings(story_library_path=str(tmp_path)))
    maker = Maker()
    app.state.guides = Guides(tmp_path, maker)
    wanted = {"kind": "summary", "story": "Lantern Marsh", "approved": True}
    local = {"X-Chronicles-Local": "1"}
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.post("/api/guides", json=wanted)).status_code == 403
        refused = await client.post(
            "/api/guides", json={**wanted, "approved": False}, headers=local
        )
        assert refused.status_code == 409
        assert maker.calls == 0
        job = (await client.post("/api/guides", json=wanted, headers=local)).json()
        assert job["key"] == guide_key(GuideRequest.model_validate(wanted))
        await app.state.guides.jobs.tasks[job["key"]]
        stopped = (await client.get(f"/api/guides/{job['key']}")).json()
        assert stopped["job"]["error"] == "all_providers_unavailable"
        assert stopped["guide"] is None
        await client.post(f"/api/guides/{job['key']}/resume", headers=local)
        await app.state.guides.jobs.tasks[job["key"]]
        done = (await client.get(f"/api/guides/{job['key']}")).json()
        assert done["job"]["state"] == "ready"
        assert done["job"]["theme"]["style"] == "gothic"
        assert done["job"]["theme"]["hero"] == "split"
        assert list(done["job"]["pictures"]["cast"]) == ["Wren Alder"]
        assert stopped["job"]["theme"]["style"] != "gothic"
        assert done["guide"]["title"] == "Lantern Marsh: summary and cast"
        # Asking again opens the saved page without building it twice.
        again = (await client.post("/api/guides", json=wanted, headers=local)).json()
        assert (again["state"], maker.calls) == ("ready", 2)
        rewrite = f"/api/guides/{job['key']}/resume"
        assert (await client.post(rewrite, headers=local)).status_code == 202
        await app.state.guides.jobs.tasks[job["key"]]
        assert maker.calls == 3
        # The story keeps the look it was first given.
        assert maker.looks == 1
        listed = (await client.get("/api/guides")).json()["jobs"]
        assert [j["key"] for j in listed] == [job["key"]]
        assert (await client.get("/api/guides/unknown")).status_code == 404


def picture(number: int) -> Picture:
    return Picture(
        url=f"https://s4.anilist.co/file/{number}.png",
        page=f"https://anilist.co/character/{number}",
        credit="AniList",
    )


def figure(name: str, number: int = 1, *others: str) -> Figure:
    return Figure(names=[name, *others], picture=picture(number))


def test_a_portrait_is_used_only_when_the_name_clearly_matches() -> None:
    art = StoryArt(
        figures=[
            figure("Wren Alder", 1),
            figure("Tobin Euclius", 2),
            figure("Mara Fen", 3),
            figure("Mara Reed", 4),
            figure("Old Lamp", 5, "灯"),
        ]
    )
    assert portrait(art, "Wren Alder") == picture(1)
    assert portrait(art, "Wren") == picture(1)
    # A family name spelt another way still finds the one person of that first name.
    assert portrait(art, "Tobin Juukulius") == picture(2)
    assert portrait(art, "Mara") is None
    assert portrait(art, "Mara Reed") == picture(4)
    assert portrait(art, "Alder Wren") == picture(1)
    assert portrait(art, "Nobody Here") is None


def test_pictures_come_only_from_the_allowed_hosts() -> None:
    with pytest.raises(ValueError):
        Picture(url="https://example.org/a.png", page="https://anilist.co/x", credit="AniList")


@pytest.mark.asyncio
async def test_the_illustrator_takes_the_matching_work_and_a_banner_from_any() -> None:
    class Wall:
        async def works(self, story: str) -> list[Work]:
            return [
                Work(id=1, titles=["Lantern Marsh Zero"], about="spin-off", banner=picture(9)),
                Work(id=2, titles=["Lantern Marsh"], about="series", cover=picture(8)),
            ]

        async def figures(self, work: int) -> list[Figure]:
            assert work == 2
            return [figure("Wren Alder")]

    async def never(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        raise AssertionError("A plain title needs no model")

    art = await illustrate("Lantern Marsh", Wall(), never, lambda _m: None)
    assert art is not None
    assert (art.cover, art.banner) == (picture(8), picture(9))
    shown = look(art, [], "Lantern Marsh", "Wren Alder", ["Wren Alder", "Nobody"])
    assert shown.subject == picture(1)
    assert list(shown.cast) == ["Wren Alder"]


@pytest.mark.asyncio
async def test_anilist_keeps_only_usable_picture_addresses() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        wanted = json.loads(request.content)["query"]
        if "search" in wanted:
            media = {
                "id": 7,
                "type": "ANIME",
                "title": {"english": "Lantern Marsh"},
                "siteUrl": "https://anilist.co/anime/7",
                "bannerImage": "https://elsewhere.example/b.jpg",
                "coverImage": {"large": "https://s4.anilist.co/c.jpg", "color": "#aa22cc"},
            }
            return httpx.Response(200, json={"data": {"Page": {"media": [media]}}})
        nodes = [
            {
                "name": {"full": "Wren Alder"},
                "image": {"large": "https://s4.anilist.co/w.png"},
                "siteUrl": "https://anilist.co/character/1",
            },
            {
                "name": {"full": "No Face"},
                "image": {"large": "https://s4.anilist.co/default.jpg"},
                "siteUrl": "https://anilist.co/character/2",
            },
        ]
        characters = {"pageInfo": {"hasNextPage": False}, "nodes": nodes}
        return httpx.Response(200, json={"data": {"Media": {"characters": characters}}})

    service = AniList(httpx.MockTransport(answer))
    [work] = await service.works("Lantern Marsh")
    assert (work.banner, work.colour) == (None, "#aa22cc")
    assert [f.names for f in await service.figures(7)] == [["Wren Alder"]]
    limited = AniList(httpx.MockTransport(lambda _r: httpx.Response(429)))
    with pytest.raises(SourceRejected, match="rate_limited"):
        await limited.works("Lantern Marsh")


def test_the_article_picture_skips_icons() -> None:
    body = HTML.replace(
        "<p>Lantern Marsh is",
        '<table class="infobox"><tr><td>'
        '<a href="/wiki/File:Icon.png"><img src="//upload.wikimedia.org/i.png" width="20"></a>'
        '<a href="/wiki/File:Cover.png">'
        '<img src="//upload.wikimedia.org/c.png?x=1" width="250"></a>'
        "</td></tr></table><p>Lantern Marsh is",
    )
    page = parse_article(body, "https://en.wikipedia.org/wiki/Lantern_Marsh", "en")
    assert page.image == (
        "https://upload.wikimedia.org/c.png",
        "https://en.wikipedia.org/wiki/File:Cover.png",
    )


def test_stories_without_a_design_still_differ_and_stay_readable() -> None:
    designs = [colours(fallback_direction(f"story-{n}")) for n in range(12)]
    assert len({(d["hero"], d["shape"], d["ambience"]) for d in designs}) > 4
    assert colours(fallback_direction("story-1")) == designs[1]
    assert {"ground", "accent", "thread"} <= set(designs[0])


@pytest.mark.asyncio
async def test_the_art_director_reads_genres_and_gives_up_quietly() -> None:
    async def chosen(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        assert data_of(prompt)["genres"] == ["Fantasy"]
        return schema.model_validate(
            {"ground": "#101030", "accent": "#ffc857", "second": "#6cb8ff", "hero": "poster"}
        )

    design = await direct("Lantern Marsh", "A lamp.", ["Fantasy"], "", chosen)
    assert design is not None
    assert (design.hero, design.shape) == ("poster", "soft")

    async def failing(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        raise InferenceFailure("all_providers_unavailable")

    assert await direct("Lantern Marsh", "", [], "", failing) is None


@pytest.mark.asyncio
async def test_added_pages_are_read_for_the_subject_and_refusals_are_noted() -> None:
    class Reader:
        async def read(self, url: str) -> Article:
            if "refused" in url:
                raise SourceRejected("source_refused_by_robots")
            return Article(
                title="A fan's notes",
                url=url,
                language="web",
                licence="Not stated",
                revision="",
                blocks=[
                    Block(
                        (),
                        "Wren Alder once ferried the whole village across the marsh, "
                        "through a single long night of fog.",
                    ),
                    Block((), "A long paragraph about something else, with no names in it."),
                ],
            )

    links = ["https://notes.example/wren", "https://refused.example/page"]
    found, notes = await added_passages(Reader(), links, "character", "Wren Alder", lambda _m: None)
    assert [p.block.text.startswith("Wren Alder once") for p in found] == [True]
    assert notes == ["Could not read https://refused.example/page: source_refused_by_robots"]
    guide = await build_guide(
        "character",
        "Lantern Marsh",
        "Wren Alder",
        "Lantern Marsh",
        "",
        Shelf(),
        model,
        model,
        lambda _m: None,
        links,
        Reader(),
    )
    # The page is still written, and says which added page it could not use.
    assert any(note.startswith("Could not read https://refused") for note in guide.notes)


@pytest.mark.asyncio
async def test_refused_sites_are_never_fetched() -> None:
    for url in (
        "https://www.reddit.com/r/x",
        "https://x.fandom.com/wiki/Y",
        "https://myanimelist.net/character/1",
        "https://gamerant.com/a",
    ):
        with pytest.raises(SourceRejected, match="refuses"):
            await WebPages().read(url)


def test_added_links_make_a_different_page_and_must_be_secure() -> None:
    plain_request = {"kind": "summary", "story": "Lantern Marsh", "approved": True}
    with_link = {**plain_request, "links": ["https://notes.example/a"]}
    assert guide_key(GuideRequest.model_validate(plain_request)) != guide_key(
        GuideRequest.model_validate(with_link)
    )
    for links in (["http://notes.example/a"], ["https://a.example/1"] * 7):
        with pytest.raises(ValueError):
            GuideRequest.model_validate({**plain_request, "links": links})


def test_people_are_pictured_once_where_they_are_first_named() -> None:
    art = StoryArt(
        figures=[
            figure("Wren Alder", 1),
            figure("Tobin Reed", 2),
            figure("Mara Reed", 3),
            figure("All Seer", 4),
            figure("Pip", 5),
        ]
    )
    shown = mentions(
        art,
        [
            ("A:0", "All of them waited. Pip saw Tobin Reed before the Reed clan did."),
            ("A:1", "Alder Wren and Tobin left; Mara Reed stayed. Pip slept."),
        ],
    )
    assert [m.name for m in shown["A:0"]] == ["Pip", "Tobin Reed"]
    assert [m.name for m in shown["A:1"]] == ["Wren Alder", "Mara Reed"]
    assert "A:0" not in mentions(art, [("A:0", "Reed beds and all the rest.")])
    assert mentions(art, [("A:0", "Pip ran.")], picture(5)) == {}


@pytest.mark.asyncio
async def test_a_character_also_gets_the_episodes_that_name_them() -> None:
    season = article(
        "Lantern Marsh season 1",
        blocks=[
            Block(("Episodes", 'Episode 1: "Fog"'), "Wren rows out alone."),
            Block(("Episodes", 'Episode 2: "Reeds"'), "Tobin cuts reeds for all of them."),
        ],
    )
    found = await select_character(
        [CAST_PAGE, season], "Lantern Marsh", "Wren Alder", model, lambda _m: None
    )
    told = [p.block.text for p in found if p.article is season]
    assert told == ["Wren rows out alone."]
    shorts = article(
        "Lantern Marsh shorts",
        blocks=[Block(("Episodes", "Episode 9"), "Wren juggles lamps for a joke.")],
    )
    found = await select_character(
        [CAST_PAGE, shorts, season], "Lantern Marsh", "Wren Alder", model, lambda _m: None
    )
    assert not any(p.article is shorts and "juggles" in p.block.text for p in found)
    assert not mentions_name("All of them waited for one more.", "All For One")
    assert mentions_name("He feared All For One.", "All For One")


class Searched:
    def __init__(self) -> None:
        self.queries: list[str] = []

    async def search(self, query: str) -> list[Found]:
        self.queries.append(query)
        pages = [
            ("Wren Alder", "https://marsh.example/wiki/Wren_Alder"),
            ("Wren Alder notes", "https://closed.example/wren"),
            ("Lantern Marsh fans", "https://x.fandom.com/wiki/Wren"),
            ("Lantern Marsh", "https://en.wikipedia.org/wiki/Lantern_Marsh"),
            ("Unrelated recipes", "https://soup.example/leek"),
            ("Wren Alder video", "https://www.youtube.com/watch?v=1"),
            ("Wren Alder", "http://insecure.example/wren"),
        ]
        return [Found(title=title, url=url) for title, url in pages]


@pytest.mark.asyncio
async def test_the_researcher_offers_only_screened_pages() -> None:
    class Rules:
        async def refused(self, url: str) -> str:
            return "its crawl rules refuse automated reading" if "closed" in url else ""

    search = Searched()
    found = await research(
        "character", "Lantern Marsh", "Wren Alder", search, Rules(), lambda _m: None
    )
    assert len(search.queries) == 3
    assert [(c.site, c.allowed) for c in found] == [
        ("marsh.example", True),
        ("closed.example", False),
        ("x.fandom.com", False),
    ]
    assert "Fandom" in found[2].reason


def test_search_addresses_come_from_the_tool_not_the_models_words() -> None:
    reply = {
        "choices": [
            {
                "message": {
                    "content": "See https://invented.example/page",
                    "executed_tools": [
                        {
                            "search_results": {
                                "results": [{"title": "A", "url": "https://a.example"}]
                            }
                        },
                        {"search_results": None},
                    ],
                }
            }
        ]
    }
    assert [f.url for f in results_of(reply)] == ["https://a.example"]
    with pytest.raises(SourceRejected, match="unreadable"):
        results_of({})


@pytest.mark.asyncio
async def test_search_needs_a_key_and_reports_a_limit() -> None:
    with pytest.raises(SourceRejected, match="not_configured"):
        await GroqSearch(Settings(groq_api_key_1=None)).search("x")
    limited = GroqSearch(
        Settings(groq_api_key_1="k", groq_model="m"),
        httpx.MockTransport(lambda _r: httpx.Response(429)),
    )
    with pytest.raises(SourceRejected, match="rate_limited"):
        await limited.search("x")


LINE = "A long paragraph about the marsh that only appears once the page is read in full {}."


def page(count: int) -> str:
    body = "".join(f"<p>{LINE.format(n)}</p>" for n in range(count))
    return (
        "<html><head><title>Marsh notes</title></head><body><nav><p>"
        + LINE.format("menu")
        + f"</p></nav><article><h2>The ferry</h2>{body}</article></body></html>"
    )


def test_page_text_keeps_paragraphs_apart_and_leaves_menus_out() -> None:
    title, blocks = page_text(page(3))
    assert title == "Marsh notes"
    assert [b.text for b in blocks] == [LINE.format(n) for n in range(3)]
    assert blocks[0].path == ("The ferry",)


@pytest.mark.asyncio
async def test_the_browser_is_used_only_for_pages_that_arrive_empty() -> None:
    class Fetcher:
        def __init__(self, served: int | str, address: str = "") -> None:
            self.served, self.address, self.rendered = served, address, 0

        async def get_html(self, url: str) -> tuple[str, str]:
            if isinstance(self.served, str):
                raise SourceRejected(self.served)
            return page(self.served), self.address or url

        async def render_html(self, url: str) -> str:
            self.rendered += 1
            return page(4)

    async def read(fetcher: Fetcher) -> Article:
        return await WebPages(fetcher).read("https://marsh.example/a")  # type: ignore[arg-type]

    empty = Fetcher(0)
    assert (len((await read(empty)).blocks), empty.rendered) == (4, 1)
    full = Fetcher(5)
    assert (len((await read(full)).blocks), full.rendered) == (5, 0)
    for failure in ("robots_disallowed", "source_response_rejected", "source_access_challenge"):
        blocked = Fetcher(failure)
        with pytest.raises(SourceRejected, match=failure):
            await read(blocked)
        assert blocked.rendered == 0
    moved = Fetcher(5, "https://x.fandom.com/wiki/Y")
    with pytest.raises(SourceRejected, match="refuses"):
        await read(moved)


@pytest.mark.asyncio
async def test_finding_pages_needs_the_local_header(tmp_path: Path) -> None:
    app = create_app(Settings(story_library_path=str(tmp_path)))
    app.state.guides = Guides(tmp_path, Maker(), Searched())
    wanted = {"kind": "summary", "story": "Lantern Marsh"}
    async with AsyncClient(transport=ASGITransport(app), base_url="http://test") as client:
        assert (await client.post("/api/guides/research", json=wanted)).status_code == 403


@pytest.mark.asyncio
async def test_episodes_are_told_apart_and_never_become_the_latest_status() -> None:
    def source(number: int, heading: str) -> GuideSource:
        return GuideSource(
            number=number,
            title="Lantern Marsh",
            url="https://en.wikipedia.org/wiki/Lantern_Marsh",
            language="en",
            heading=heading,
            text=f"Passage {number} about Wren.",
        )

    used: dict[str, list[str]] = {}

    async def writer(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        if schema.__name__ == "Sorting":
            assert list(data_of(prompt)) == ["1", "2"]
            assert '"moments"' not in prompt
            return schema.model_validate({"sections": [{"key": "arcs", "numbers": [1, 2]}]})
        if schema.__name__ == "SectionDraft":
            used[prompt.split("'")[1]] = list(data_of(prompt)["sources"])
        return await model(prompt, schema, task)

    sources = [
        source(1, "Chapter 5"),
        source(2, "Chapter 6"),
        source(3, 'Episodes / Episode 1: "Fog"'),
    ]
    sections, _notes = await write_sections("Wren", "character", sources, writer, lambda _m: None)
    assert used["Moments from the episodes"] == ["3"]
    assert used["Latest known status"] == ["1", "2"]
    assert "Moments from the episodes" in [s.heading for s in sections]
    bare, _notes = await write_sections("Wren", "character", sources[:2], writer, lambda _m: None)
    assert "Moments from the episodes" not in [s.heading for s in bare]


MARSH = "In Chapter 2, Wren rows across the marsh at night and finds the missing lamp."


def passage(number: int, text: str) -> GuideSource:
    return GuideSource(
        number=number,
        title="Lantern Marsh",
        url="https://en.wikipedia.org/wiki/Lantern_Marsh",
        language="en",
        text=text,
    )


def checker(quotes: dict[int, str]) -> Any:
    """A first reader that doubts everything, rewrites nothing, then offers these quotes."""
    asked: list[str] = []

    async def infer(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        assert task == "verification"
        asked.append(schema.__name__)
        if schema.__name__ == "Verdicts":
            numbers = data_of(prompt)["sentences"]
            return schema.model_validate(
                {"verdicts": [{"number": int(n), "supported": False} for n in numbers]}
            )
        if schema.__name__ == "Proofs":
            return schema.model_validate(
                {"proofs": [{"number": n, "quote": q} for n, q in quotes.items()]}
            )
        return schema.model_validate({})

    infer.asked = asked  # type: ignore[attr-defined]
    return infer


@pytest.mark.asyncio
async def test_a_sentence_proven_by_real_words_survives_a_wrong_verdict() -> None:
    sources = [passage(1, "Nothing here."), passage(2, MARSH)]
    draft = GuideParagraph(text="Wren rows across the marsh and finds the lamp.", cites=[1])
    infer = checker({1: "Wren rows across the marsh at night and finds the missing lamp"})
    checked = await supported([draft], sources, infer)
    assert ([p.text for p in checked.paragraphs], checked.removed) == ([draft.text], [])
    # The passage that proves it is cited from then on.
    assert checked.paragraphs[0].cites == [1, 2]
    assert infer.asked == ["Verdicts", "Review", "Breakdown", "Rewrites", "Proofs"]


@pytest.mark.asyncio
async def test_invented_unrelated_or_short_quotes_prove_nothing() -> None:
    sources = [passage(1, MARSH)]
    claim = "Tobin burns the village granary to the ground before dawn."
    for quote in (
        "Tobin burns the village granary to the ground before dawn",
        "Wren rows across the marsh at night and finds the missing lamp",
        "the missing lamp",
        "",
    ):
        draft = GuideParagraph(text=claim, cites=[1])
        checked = await supported([draft], sources, checker({1: quote}))
        assert (checked.paragraphs, checked.removed) == ([], [claim]), quote
    wrong_figure = "In Chapter 7, Wren rows across the marsh and finds the missing lamp."
    quote = "Wren rows across the marsh at night and finds the missing lamp"
    assert proven(wrong_figure, quote, sources) is None
    assert proven(wrong_figure.replace("7", "2"), quote, sources) == [1]


def test_a_sentence_joining_two_events_may_be_proven_by_a_span_for_each() -> None:
    sources = [passage(1, MARSH), passage(2, "At dawn Tobin hangs the lamp on the old post.")]
    sentence = "Wren finds the missing lamp, and Tobin hangs it on the post at dawn."
    first = "Wren rows across the marsh at night and finds the missing lamp"
    second = "At dawn Tobin hangs the lamp on the old post"
    assert proven(sentence, f"{first} | {second}", sources) == [1, 2]
    # Every span has to be real and long enough to say something.
    assert proven(sentence, f"{first} | Tobin hangs the lamp on a golden post", sources) is None
    assert proven(sentence, f"{first} | at dawn", sources) is None


@pytest.mark.asyncio
async def test_citations_written_into_the_text_still_count() -> None:
    async def writer(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        if schema.__name__ == "Sorting":
            return schema.model_validate({"sections": [{"key": "events", "numbers": [1]}]})
        if schema.__name__ == "SectionDraft":
            text = "Wren rows across the marsh. (Sources: 1, 9)"
            return schema.model_validate({"paragraphs": [{"text": text, "sources": []}]})
        return schema.model_validate({})

    sections, notes = await write_sections(
        "the arc", "arc", [passage(1, MARSH)], writer, lambda _m: None
    )
    written = [p for s in sections for p in s.paragraphs]
    assert [(p.text, p.cites) for p in written] == [("Wren rows across the marsh.", [1])]
    assert notes == []


@pytest.mark.asyncio
async def test_a_draft_with_no_doubts_is_left_alone() -> None:
    asked: list[str] = []

    async def agree(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        asked.append(schema.__name__)
        return schema.model_validate({})

    draft = GuideParagraph(text="Wren rows. She waits.", cites=[1])
    checked = await supported([draft], [passage(1, MARSH)], agree)
    assert (checked.paragraphs, checked.removed, checked.reworded) == ([draft], [], [])
    assert asked == ["Verdicts", "Review", "Breakdown"]


def replies(**answers: Any) -> Any:
    """A checker that gives each question its answer, and nothing to the others."""

    async def infer(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        answer = answers.get(schema.__name__, {})
        return schema.model_validate(answer(prompt) if callable(answer) else answer)

    return infer


INVENTED = "Wren rows across the marsh and turns the lamp to stone."
UNQUOTED = {"sentences": [{"number": 1, "claims": [{"claim": "turns the lamp to stone"}]}]}


@pytest.mark.asyncio
async def test_a_claim_without_passage_words_is_rewritten_from_the_passages() -> None:
    mended = "Wren rows across the marsh at night and finds the missing lamp."
    infer = replies(Breakdown=UNQUOTED, Rewrites={"sentences": [{"number": 1, "text": mended}]})
    draft = GuideParagraph(text=INVENTED, cites=[1])
    checked = await supported([draft], [passage(1, MARSH)], infer)
    assert [p.text for p in checked.paragraphs] == [mended]
    assert (checked.reworded, checked.removed) == ([(INVENTED, mended)], [])


@pytest.mark.asyncio
async def test_a_rewrite_may_not_bring_in_anything_of_its_own() -> None:
    for text in (
        "Wren rows across the marsh and sells the lamp.",
        "Wren rows across the marsh at night on 7 boats.",
        "Wren rows across the marsh... finds the missing lamp.",
        "finding the missing lamp across the marsh.",
    ):
        infer = replies(Breakdown=UNQUOTED, Rewrites={"sentences": [{"number": 1, "text": text}]})
        draft = GuideParagraph(text=INVENTED, cites=[1])
        checked = await supported([draft], [passage(1, MARSH)], infer)
        # With no acceptable rewrite and no words proving the sentence, it goes.
        assert (checked.paragraphs, checked.removed) == ([], [INVENTED]), text
    assert brings_in("Wren found lamps.", "Wren finds a lamp.", [passage(1, MARSH)]) == ["found"]


@pytest.mark.asyncio
async def test_a_suspect_part_is_cleared_only_by_words_a_passage_holds() -> None:
    review = {"sentences": [{"number": 1, "added": ["finds the lamp", "not in the sentence"]}]}
    draft = GuideParagraph(text="Wren rows out and finds the lamp.", cites=[1])
    for quote, doubted in (("finds the missing lamp", False), ("finds a golden lamp", True)):
        seen: list[Any] = []

        def settle(prompt: str, quote: str = quote, seen: list[Any] = seen) -> Any:
            seen.append(data_of(prompt)["parts"])
            return {"items": [{"number": 1, "verdict": "same", "quote": quote}]}

        infer = replies(Review=review, Suspects=settle)
        checked = await supported([draft], [passage(1, MARSH)], infer)
        assert [p["part"] for p in seen[0].values()] == ["finds the lamp"]
        assert bool(checked.removed) is doubted, quote


@pytest.mark.asyncio
async def test_claims_listed_with_no_quotes_are_asked_again_in_smaller_groups() -> None:
    asked: list[int] = []

    def breakdown(prompt: str) -> Any:
        numbers = [int(n) for n in data_of(prompt)["sentences"]]
        asked.append(len(numbers))
        # The first, large question comes back with every quote empty.
        quote = "" if len(asked) == 1 else "Wren rows across the marsh...finds the missing lamp"
        claims = [{"claim": "Wren rows", "quote": quote}]
        return {"sentences": [{"number": n, "claims": claims} for n in numbers]}

    draft = GuideParagraph(text=" ".join(["Wren rows."] * 6), cites=[1])
    checked = await supported([draft], [passage(1, MARSH)], replies(Breakdown=breakdown))
    assert asked == [6, 3, 3]
    assert (checked.removed, checked.reworded) == ([], [])


def test_punctuation_inside_a_quoted_title_does_not_end_a_sentence() -> None:
    text = 'The episode "Off to Sea!! A Finale!" ends it. Wren leaves.'
    assert sentences(text) == ['The episode "Off to Sea!! A Finale!" ends it.', "Wren leaves."]


def test_a_quote_about_swapped_people_proves_nothing() -> None:
    sources = [passage(1, "Rem questions Subaru, saying that Emilia cannot trust a stranger.")]
    quote = "Rem questions Subaru, saying that Emilia cannot trust a stranger"
    assert proven("Rem questions Subaru about a stranger Emilia cannot trust.", quote, sources)
    for claim in (
        "Emilia questions Subaru, saying that she cannot trust a stranger.",
        "Subaru questions Rem, saying that Emilia cannot trust a stranger.",
    ):
        assert proven(claim, quote, sources) is None, claim
    # A sentence that opens with a pronoun names nobody to compare.
    assert proven("She cannot trust a stranger, as questions show.", quote, sources) == [1]


@pytest.mark.asyncio
async def test_a_named_arc_is_sought_through_the_season_pages() -> None:
    told = [Block(("Episodes", f"Episode {n}"), "Wren sails to Mistfall.") for n in range(5)]
    wrong = article("Lantern Marsh season 1", blocks=[Block(("Episodes", "Episode 1"), "Fog.")])
    right = article("Lantern Marsh season 3", blocks=told)
    main = article(
        "Lantern Marsh",
        links=[
            ("Lantern Marsh season 1", "1"),
            ("Lantern Marsh season 2", "2"),
            ("Lantern Marsh season 3", "3"),
            ("Another story season 1", "x"),
        ],
    )

    class Pages(Shelf):
        def __init__(self) -> None:
            self.pages = {a.url: a for a in (wrong, right)}

    async def first_only(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        return schema.model_validate({"numbers": [1]})

    found = await related_pages(
        Pages(), main, "arc", "Lantern Marsh", "Mistfall arc", first_only, lambda _m: None
    )
    assert [a.title for a in found] == [main.title, wrong.title, right.title]
    assert arc_words("Arc 3") == []
    assert arc_words("The Mistfall Saga") == ["mistfall"]


@pytest.mark.asyncio
async def test_each_character_list_is_searched_on_its_own() -> None:
    episodes = article(
        "Lantern Marsh season 1",
        blocks=[Block(("Episodes", f"Episode {n}"), "Fog.") for n in range(900)],
    )
    other = article(
        "灯泽角色列表", "zh", blocks=[Block(("人物", "Wren Alder"), "掌灯的摆渡人。" * 3)]
    )
    offered: list[int] = []

    async def pick_wren(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        options = data_of(prompt)
        offered.append(len(options))
        return schema.model_validate(
            {"numbers": [int(n) for n, text in options.items() if "Wren" in text]}
        )

    found = await select_character(
        [episodes, CAST_PAGE, other], "Lantern Marsh", "Wren Alder", pick_wren, lambda _m: None
    )
    assert {p.article.language for p in found} == {"en", "zh"}
    assert all(count < 10 for count in offered)


@pytest.mark.asyncio
async def test_a_much_shorter_rewrite_does_not_replace_the_page(tmp_path: Path) -> None:
    full = await build("summary")
    long = full.model_copy(deep=True)
    long.sections[0].paragraphs[0].text = "Wren keeps the lamp. " * 40
    short = full.model_copy(deep=True)
    pages = [long, short, long.model_copy(update={"title": "Newer"})]

    class Writer(Maker):
        async def make(self, request: GuideRequest, report: Any) -> Guide:
            return pages.pop(0)

    guides = Guides(tmp_path, Writer())
    job = guides.jobs.start(GuideRequest(kind="summary", story="Lantern Marsh", approved=True))
    await guides.jobs.tasks[job.key]
    guides.jobs.resume(job.key)
    await guides.jobs.tasks[job.key]
    kept = guides.files.guide(job.key)
    assert kept == long
    assert "earlier page was kept" in guides.jobs.get(job.key).notice
    guides.jobs.resume(job.key)
    await guides.jobs.tasks[job.key]
    newest = guides.files.guide(job.key)
    assert newest is not None and newest.title == "Newer"
    assert guides.jobs.get(job.key).notice == ""


@pytest.mark.asyncio
async def test_a_rewrite_that_loses_a_section_does_not_replace_the_page(tmp_path: Path) -> None:
    full = await build("summary")
    ending = GuideSection(heading="How it ends", paragraphs=full.sections[0].paragraphs)
    earlier = full.model_copy(update={"sections": [*full.sections, ending]})
    emptied = ending.model_copy(update={"paragraphs": []})
    pages = [
        earlier,
        full.model_copy(update={"sections": [*full.sections, emptied]}),
        earlier.model_copy(update={"cast": []}),
    ]

    class Writer(Maker):
        async def make(self, request: GuideRequest, report: Any) -> Guide:
            return pages.pop(0)

    guides = Guides(tmp_path, Writer())
    job = guides.jobs.start(GuideRequest(kind="summary", story="Lantern Marsh", approved=True))
    await guides.jobs.tasks[job.key]
    for lost in ("'How it ends'", "the cast"):
        guides.jobs.resume(job.key)
        await guides.jobs.tasks[job.key]
        assert guides.files.guide(job.key) == earlier
        assert f"lost {lost}, so your earlier page was kept" in guides.jobs.get(job.key).notice


def season(count: int) -> Article:
    return article(
        "Lantern Marsh season 1",
        blocks=[
            Block(("Episodes", f'Episode {n}: "Night {n}"'), "Wren rows out.")
            for n in range(1, count + 1)
        ],
    )


def episode_numbers(passages: list[Passage]) -> list[int]:
    return [int(p.block.path[-1].split()[1].rstrip(":")) for p in passages if p.block.path[1:]]


def arc_picker(first: set[int], later: set[int]) -> Any:
    """Picks ``first`` from the opening question and ``later`` from those that follow it."""

    async def pick(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        wanted = later if "come straight after" in prompt else first
        numbers = []
        for number, text in data_of(prompt).items():
            episode = re.search(r"Episode (\d+)", text)
            if episode is None or int(episode[1]) in wanted:
                numbers.append(int(number))
        return schema.model_validate({"numbers": numbers})

    return pick


@pytest.mark.asyncio
async def test_an_arc_keeps_its_ending_and_the_episodes_between() -> None:
    plot = article("灯泽", "zh", blocks=[Block(("故事",), "雷恩找到了灯。")])
    # The opening question misses episode 7 and everything after 16. The arc ends at 20,
    # and 28 is a stray.
    pick = arc_picker(set(range(5, 17)) - {7}, {17, 18, 19, 20, 28})

    found = await select_arc([season(30), plot], "Lantern Marsh", "Mistfall", pick, print)
    assert episode_numbers(found) == list(range(5, 21))
    assert found[-1].article.language == "zh"


@pytest.mark.asyncio
async def test_a_long_arc_is_followed_to_its_end_and_no_further() -> None:
    pick = arc_picker(set(range(5, 11)), set(range(5, 36)))

    found = await select_arc([season(60)], "Lantern Marsh", "Mistfall", pick, print)
    assert episode_numbers(found) == list(range(5, 36))


@pytest.mark.asyncio
async def test_a_long_list_of_choices_is_offered_in_several_calls() -> None:
    options = [f"option {n} " + "x" * 3000 for n in range(7)]
    sizes: list[int] = []

    async def first_of_each(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        sizes.append(len(data_of(prompt)))
        return schema.model_validate({"numbers": [1, 99]})

    assert await choose("Pick.", options, first_of_each, 10) == [0, 2, 4, 6]
    assert sizes == [2, 2, 2, 1]
    assert await choose("Pick.", options, first_of_each, 2) == [0, 2]
    assert await choose("Pick.", [], first_of_each, 2) == []
    assert Settings(_env_file=None).groq_structured_output_method == "json_schema"


def stopping_writer(asked: list[str], first: Any) -> Any:
    """A writer whose first answer uses only the passages ``first`` keeps."""

    async def write(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        if schema.__name__ == "Sorting":
            numbers = [int(n) for n in data_of(prompt)]
            return schema.model_validate({"sections": [{"key": "events", "numbers": numbers}]})
        if schema.__name__ == "SectionDraft":
            asked.append(prompt)
            numbers = [int(n) for n in data_of(prompt)["sources"]]
            used = numbers if "leaving none out" in prompt else first(numbers)
            paragraph = {"text": f"Night {used[0]}.", "sources": used}
            return schema.model_validate({"paragraphs": [paragraph]})
        # The checker is satisfied.
        return schema.model_validate({})

    return write


@pytest.mark.asyncio
async def test_events_the_writer_passes_over_are_asked_for_again() -> None:
    sources = [
        GuideSource(
            number=n,
            title="Lantern Marsh",
            url="https://en.wikipedia.org/wiki/Lantern_Marsh",
            language="en",
            heading=f"Episode {n}",
            text=f"Night {n}.",
        )
        for n in range(1, 6)
    ]
    asked: list[str] = []
    writer = stopping_writer(asked, lambda numbers: [numbers[0], numbers[-1]])
    sections, notes = await write_sections("the arc", "arc", sources, writer, lambda _m: None)
    events = next(s for s in sections if s.heading == "What happens")
    # The whole section is written again, so what was skipped lands where it happens.
    assert [p.cites for p in events.paragraphs] == [[1, 2, 3, 4, 5]]
    assert list(data_of(asked[1])["sources"]) == ["1", "2", "3", "4", "5"]
    assert notes == []

    # A second attempt that covers no more leaves the first one, and says what is missing.
    asked.clear()
    stubborn = stopping_writer(asked, lambda numbers: numbers[:1])

    async def never(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        return await stubborn(prompt.replace("leaving none out", ""), schema, task)

    sections, notes = await write_sections("the arc", "arc", sources, never, lambda _m: None)
    events = next(s for s in sections if s.heading == "What happens")
    assert [p.cites for p in events.paragraphs] == [[1]]
    assert notes == ["Not told in 'What happens': Episode 2; Episode 3; Episode 4; Episode 5"]

    # A second attempt the models cannot answer does not lose the page.
    asked.clear()
    stubborn = stopping_writer(asked, lambda numbers: numbers[:1])

    async def broken(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        if "leaving none out" in prompt:
            raise InferenceFailure("structured_output_exhausted")
        return await stubborn(prompt, schema, task)

    sections, notes = await write_sections("the arc", "arc", sources, broken, lambda _m: None)
    assert [p.cites for s in sections for p in s.paragraphs] == [[1]]
    assert notes[0].startswith("Not told in 'What happens'")

    # One passage left over is not worth another question.
    asked.clear()
    writer = stopping_writer(asked, lambda numbers: numbers[:-1])
    await write_sections("the arc", "arc", sources, writer, lambda _m: None)
    assert len(asked) == 1


ANIME = article(
    "灯泽 (アニメ)",
    "ja",
    blocks=[
        Block(
            ("アニメオリジナルストーリー", "霧の砦編（第11話 - 第13話）"),
            "帰路についたレンの舟は、霧の砦の真ん中に流れ着いた。",
        ),
        Block(("アニメオリジナルストーリー", "山編（第40話 - 第42話）"), "レンは山を越えた。"),
        Block(("放送局",), "第11話 - 第13話は夜に放送された。"),
    ],
)
MARSH_PLOT = article(
    "灯泽",
    "ja",
    blocks=[
        Block(("あらすじ", "霧編"), "レンは霧の中で灯を見つけて救った。"),
        Block(("あらすじ", "町編"), "霧から帰ったレンは舟で町に着いた。"),
    ],
    links=[("灯泽 (アニメ)", "anime"), ("別の話 (アニメ)", "x"), ("灯泽 (映画)", "film")],
)


def night(number: int, text: str) -> Passage:
    return Passage(season(1), Block(("Episodes", f'Episode {number}: "Night {number}"'), text))


def fort_finder(asked: list[str]) -> Any:
    """Finds the sentence about the fort, and offers another with words it cannot show."""

    async def find(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        asked.append(prompt)
        found = []
        for number, sentence in data_of(prompt).items():
            if "fort" in sentence:
                found.append({"number": int(number), "quote": "霧の砦の真ん中に流れ着いた"})
            if "further" in sentence:
                found.append({"number": int(number), "quote": "どこにも書かれていない言葉"})
        return schema.model_validate({"found": found})

    return find


@pytest.mark.asyncio
async def test_what_the_adaptation_added_is_kept_apart_from_the_arc() -> None:
    class Pages(Shelf):
        def __init__(self) -> None:
            self.pages = {ANIME.url: ANIME}

    others = await adaptation_pages(Pages(), [MARSH_PLOT], lambda _m: None)
    assert others == [ANIME]
    assert [(s.first, s.last) for s in added_stories(others)] == [(11, 13), (40, 42)]

    chosen = [
        night(8, "Wren sails on."),
        night(9, "Wren sails further."),
        night(10, "The lamp is saved. Her boat drifts into a fort in the fog."),
        Passage(MARSH_PLOT, MARSH_PLOT.blocks[0]),
    ]
    asked: list[str] = []
    apart = await separate_added(
        chosen, [MARSH_PLOT], others, "Lantern Marsh", fort_finder(asked), lambda _m: None
    )
    told = [p.block.text for p in apart.told]
    assert told[:3] == ["Wren sails on.", "Wren sails further.", "The lamp is saved."]
    assert [p.block.text for p in apart.added] == [
        "Her boat drifts into a fort in the fog.",
        ANIME.blocks[0].text,
    ]
    # The adapted work's own account, with what it tells next.
    assert [p.block for p in apart.original] == MARSH_PLOT.blocks
    # Only the last episodes before the added story are asked about.
    assert "Wren sails on." not in asked[0]

    # An episode inside an added story goes with it whole.
    inside = await separate_added(
        [*chosen, night(12, "The fort closes.")],
        [MARSH_PLOT],
        others,
        "Lantern Marsh",
        fort_finder([]),
        lambda _m: None,
    )
    assert "The fort closes." in [p.block.text for p in inside.added]
    assert "The fort closes." not in [p.block.text for p in inside.told]

    # An arc nowhere near an added story is left alone, and nothing is asked.
    far = [night(1, "Wren sets out.")]
    asked.clear()
    left = await separate_added(
        far, [MARSH_PLOT], others, "Lantern Marsh", fort_finder(asked), lambda _m: None
    )
    assert (left.told, left.added, asked) == (far, [], [])


@pytest.mark.asyncio
async def test_an_arc_page_marks_what_the_adaptation_added() -> None:
    main = article(
        "Lantern Marsh",
        blocks=[Block((), "Lantern Marsh is an invented story.")],
        links=[("Lantern Marsh season 1", "1")],
        languages={"ja": MARSH_PLOT.url},
    )
    episodes = article(
        "Lantern Marsh season 1",
        blocks=[
            Block(("Episodes", 'Episode 9: "Fog"'), "Wren sails on."),
            Block(
                ("Episodes", 'Episode 10: "Home"'),
                "The lamp is saved. Her boat drifts into a fort in the fog.",
            ),
        ],
    )

    class Pages(Shelf):
        def __init__(self) -> None:
            self.pages = {a.url: a for a in (main, episodes, MARSH_PLOT, ANIME)}

    find = fort_finder([])

    async def models(prompt: str, schema: type[BaseModel], task: Task) -> BaseModel:
        name = schema.__name__
        if name == "Findings":
            return await find(prompt, schema, task)
        if name == "Picks":
            return schema.model_validate({"numbers": list(range(1, 20))})
        if name == "Translations":
            english = "Wren drifted into the middle of a fort in the fog, far from the town."
            items = [{"number": int(n), "english": english} for n in data_of(prompt)]
            return schema.model_validate({"items": items})
        if name == "Sorting":
            numbers = [int(n) for n in data_of(prompt)]
            return schema.model_validate({"sections": [{"key": "events", "numbers": numbers}]})
        if name == "SectionDraft":
            numbers = [int(n) for n in data_of(prompt)["sources"]]
            paragraph = {"text": "Wren sails on.", "sources": numbers}
            return schema.model_validate({"paragraphs": [paragraph]})
        return schema.model_validate({})

    guide = await build_guide(
        "arc",
        "Lantern Marsh",
        "Fog arc",
        "Lantern Marsh",
        "",
        Pages(),
        models,
        models,
        lambda _m: None,
    )
    assert [s.heading for s in guide.sections if s.paragraphs] == ["What happens", ADDED_HEADING]
    story, added = (s for s in guide.sections if s.paragraphs)
    sources = {s.number: s for s in guide.sources}
    in_story = {n for p in story.paragraphs for n in p.cites}
    in_added = {n for p in added.paragraphs for n in p.cites}
    assert not any("Her boat" in sources[n].text for n in in_story)
    assert any(sources[n].text == "Her boat drifts into a fort in the fog." for n in in_added)
    assert any("アニメオリジナル" in sources[n].heading for n in in_added)
    assert len(sources) == len(guide.sources)
