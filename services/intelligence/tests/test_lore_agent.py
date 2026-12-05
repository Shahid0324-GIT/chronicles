import json

import httpx
import pytest

from src.application.lore_agent import Entry, Limits, Page, Researcher, holds, render
from src.application.lore_search import Library, passages
from src.application.research import SourceRejected
from src.infrastructure.lore_feed import Feed, FeedRule, lines
from src.infrastructure.lore_sites import LoreSite, LoreSites, bot_check

CITY = (
    "Narrator: The old city fell when the sky cast down a great nail upon it.\n"
    "Elder: The Hollow King dug too deep for the dark light before that day."
)
KING = "Scribe: The Hollow King dug beneath the world because he feared his own death."


def text(number, title, body):
    url = f"https://texts.test/books/{number}"
    return Entry("book", title, url), Page(url, body, "2026-12-04")


TEXTS = [
    text(1, "The Fallen City", CITY),
    text(2, "A Scribe's Page", KING),
    text(3, "Recipes", "Boil the river fish with salt and serve it while it is still warm."),
]


def model(asked):
    """Searches for what it was told, then follows the king a reading turned up."""

    async def infer(prompt, schema, task):
        data = json.loads(prompt[prompt.rindex("\n{") + 1 :])
        asked.append((schema.__name__, data))
        if schema.__name__ == "Plan":
            if "Hollow King" in data["names_seen"]:
                return schema(searches=["king feared death"])
            return schema(searches=["city fell nail"])
        if schema.__name__ == "Reading":
            findings = []
            for key, passage in data["passages"].items():
                line = passage["text"].split("\n")[0].split(": ", 1)[-1]
                findings.append({"passage": key, "statement": line, "quote": line})
                findings.append(
                    {"passage": key, "statement": "Invented.", "quote": "words that are not there"}
                )
            return schema(findings=findings, names=["Hollow King"])
        if schema.__name__ == "Trims":
            return schema(
                items=[
                    {"number": int(n), "statement": p["statement"]}
                    for n, p in data["pairs"].items()
                ]
            )
        if schema.__name__ == "Account":
            return schema(
                sections=[
                    {
                        "heading": "What led to it",
                        "sentences": [
                            {"text": "A nail fell on the city.", "notes": [1]},
                            {"text": "Fear of death led the king down.", "notes": [2]},
                            {"text": "A dragon did it.", "notes": [1]},
                            {"text": "Nothing backs this.", "notes": [99]},
                        ],
                    }
                ],
                open=["Who cast the nail?"],
            )
        verdicts = {"A nail": "stated", "Fear": "follows", "A dragon": "no", "Nothing": "stated"}
        return schema(
            items=[
                {
                    "number": int(n),
                    "support": next(v for k, v in verdicts.items() if s["sentence"].startswith(k)),
                }
                for n, s in data.items()
            ]
        )

    return infer


async def test_the_agent_follows_what_it_reads_and_writes_only_what_its_notes_support():
    asked, saved = [], []
    fake = model(asked)
    limits = Limits(rounds=3, per_search=1)
    agent = Researcher(Library(TEXTS), fake, fake, saved.append, print, limits)
    notes = await agent.run("Why did the city fall?")

    # The second text shares no word with the question; a name read in the first led there.
    assert [n.title for n in notes.notes] == ["The Fallen City", "A Scribe's Page"]
    assert [s.query for s in notes.searches][:2] == ["city fell nail", "king feared death"]
    assert notes.stopped and saved
    sentences = notes.account.sections[0].sentences
    assert [(s.text, s.kind) for s in sentences] == [
        ("A nail fell on the city.", "stated"),
        ("Fear of death led the king down.", "inferred"),
    ]
    assert notes.dropped == 2
    page = render(notes)
    assert "*(inferred)*" in page and "Who cast the nail?" in page
    assert "https://texts.test/books/2" in page and "Invented" not in page
    assert sum(name == "Plan" for name, _ in asked) >= 3  # includes the challenge


def test_search_ranks_the_matching_words_and_skips_what_was_read():
    library = Library(TEXTS)
    first = library.search("the nail from the sky", 5, set())
    assert [p.title for p in first] == ["The Fallen City"]
    assert library.search("the nail from the sky", 5, {first[0].id}) == []
    assert library.search("zeppelin", 5, set()) == []
    long = text(4, "Long", "\n".join(["word " * 100] * 10) + "\n" + "x " * 2000)
    assert all(len(p.text) <= 1_400 for p in passages(*long))


def test_a_quote_must_be_whole_words_from_the_passage():
    assert holds("sky cast down a great NAIL", CITY)
    assert not holds("ky cast down a great nai", CITY)
    assert not holds("a great nail", CITY)
    talk = "\n".join(
        [
            "Sage: All seven were called there, except me.",
            "Sage: I had the tree to guard.",
            "Boy: Why you?",
        ]
    )
    assert holds("except me. I had the tree to guard.", talk)
    assert holds("Sage: All seven were called there, except me. Sage: I had the tree", talk)
    # Two speakers are never run together into one quote.
    assert not holds("I had the tree to guard. Why you?", talk)


def test_a_bot_check_is_what_a_reader_would_see_or_its_machinery():
    assert bot_check("Please verify you are human", "<html></html>")
    assert bot_check("", '<script src="/cdn-cgi/challenge-platform/h/g/x.js">')
    assert not bot_check("Home Search", "<script>const captchaKey = 1</script>")


async def test_the_feed_gives_the_words_and_stops_when_refused():
    reply = {
        "name": "A Tale",
        "icon": "UI_Icon_1",
        "volume": [{"storyId": "7"}],
        "talk": [{"role": "Elder", "text": [{"text": "<color=red>Hear</color> me.", "next": "x"}]}],
    }
    assert list(lines(reply)) == ["A Tale", "7", "Elder: Hear me."]
    assert list(lines("Dah{RUBY#[S]x}ri {LINK#N1}keep{/LINK}")) == ["Dahri keep"]

    def answer(request):
        if request.url.path == "/api/book/5":
            return httpx.Response(200, json={"data": {"volume": [{"storyId": "7"}]}})
        if request.url.path == "/api/readable/Book7":
            return httpx.Response(200, json={"data": "The sea rose.\nThe city sank."})
        return httpx.Response(403 if "locked" in request.url.path else 404, json={})

    rule = FeedRule(
        match="/books/",
        requests=["/api/book/{id}", "/api/missing/{id}"],
        follow=[{"field": "storyId", "request": "/api/readable/Book{value}"}],
    )
    feed = Feed(pause=0, transport=httpx.MockTransport(answer))
    text = await feed.text("https://texts.test", rule, "5")
    assert text.endswith("The sea rose.\nThe city sank.")
    locked = rule.model_copy(update={"requests": ["/api/locked/{id}"]})
    with pytest.raises(SystemExit):
        await feed.text("https://texts.test", locked, "5")


def site(**changes):
    return LoreSite(
        **{
            "address": "https://texts.test",
            "lists": {"book": "/books"},
            "links": r"/books/\d+",
            "approved": "test",
            **changes,
        }
    )


async def test_only_approved_sites_are_read_and_the_library_never_fetches(tmp_path):
    with pytest.raises(SourceRejected):
        LoreSites([site(address="https://some.fandom.com")], tmp_path)
    with pytest.raises(SourceRejected):
        LoreSites([site(address="http://texts.test")], tmp_path)
    sites = LoreSites([site()], tmp_path)
    with pytest.raises(SourceRejected):
        await sites.read(Entry("book", "Elsewhere", "https://other.test/books/1"))
    entry, page = TEXTS[0]
    (tmp_path / "index-texts.test.json").write_text(
        json.dumps([entry.__dict__, TEXTS[1][0].__dict__]), "utf-8"
    )
    assert sites.library() == []
    sites.saved_at(entry.url).parent.mkdir(parents=True)
    sites.saved_at(entry.url).write_text(json.dumps(page.__dict__), "utf-8")
    assert sites.library() == [(entry, page)]
