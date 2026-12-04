import json

import pytest

from src.application.lore_agent import (
    Claim,
    Entry,
    Evidence,
    Notes,
    Page,
    Researcher,
    locate,
    parts_of,
    plain,
    render,
)
from src.application.research import SourceRejected
from src.infrastructure.lore_sites import LoreSite, LoreSites

TEXT = (
    "Narrator: The old city fell when the sky cast down a great nail upon it.\n"
    "Elder: Yet some of us say the frost had taken the city long before that day.\n"
    "Scribe: The seven wardens all gathered at the gate of the lower kingdom."
)
ENTRIES = [
    Entry("book", "The Fallen City", "https://texts.test/1"),
    Entry("book", "Locked", "https://texts.test/2"),
]


class Shelf:
    async def titles(self):
        return ENTRIES

    async def read(self, entry):
        if entry.title == "Locked":
            raise SourceRejected("source_has_no_usable_text")
        return Page(entry.url, TEXT, "2026-12-04")


def model(asked):
    """A fake that quotes one true line, one invented line and one line against."""

    async def infer(prompt, schema, task):
        data = json.loads(prompt[prompt.rindex("\n{") + 1 :])
        asked.append((schema.__name__, data))
        if schema.__name__ == "Recall":
            return schema(
                claims=[
                    {"claim": "A nail destroyed the city."},
                    {"claim": "The wardens gathered and fought."},
                    {"claim": "A dragon burned the library."},
                ]
            )
        if schema.__name__ == "Split":
            facts = {
                "A nail destroyed the city.": ["A nail fell."],
                "The wardens gathered and fought.": [
                    "The wardens gathered.",
                    "The wardens fought.",
                ],
            }
            return schema(
                claims=[
                    {"number": int(n), "facts": facts.get(text, [])}
                    for n, text in data["claims"].items()
                ]
            )
        if schema.__name__ == "Choice":
            if "statements" in data:
                return schema(read=[{"title": 1}])
            return schema(read=[{"title": n} for n in map(int, data["unread_titles"])])
        if schema.__name__ == "Extract":
            if "conclusions" in data:
                return schema(
                    evidence=[
                        {"claim": 1, "quote": "the frost had taken the city long before that day"}
                    ]
                )
            return schema(
                evidence=[
                    {
                        "claim": 1,
                        "quote": "the sky cast down a great nail upon it",
                        "speaker": "Narrator",
                    },
                    {"claim": 2, "quote": "The seven wardens all gathered at the gate"},
                    {"claim": 3, "quote": "a dragon burned every shelf of the library"},
                ],
                new=[
                    {
                        "statement": "The elders dispute how the city fell.",
                        "quote": "Yet some of us say the frost had taken the city",
                    },
                    {"statement": "Invented.", "quote": "words that are nowhere in this text"},
                ],
            )
        items = []
        for number, pair in data.items():
            against = "frost" in pair["quote"] and "nail" in pair["claim"]
            items.append(
                {
                    "number": int(number),
                    "states": [] if against else [1],
                    "contradicts": [1] if against else [],
                }
            )
        return schema(items=items)

    return infer


async def test_the_agent_labels_claims_from_quotes_it_can_find():
    asked, saved = [], []
    agent = Researcher(Shelf(), model(asked), lambda n: saved.append(n.model_copy()), print)
    notes = await agent.run("What happened to the city?")

    labels = {c.text: c.label for c in notes.claims}
    # The challenge visit found a line against, so a stated claim is no longer confirmed.
    assert labels["A nail destroyed the city."] == "partly"
    # Only one of two parts has a text.
    assert labels["The wardens gathered and fought."] == "partly"
    # An invented quote counts for nothing.
    assert labels["A dragon burned the library."] == "unchecked"
    assert labels["The elders dispute how the city fell."] == "confirmed"
    assert "Invented." not in labels
    assert [r.title for r in notes.read] == ["The Fallen City"]
    assert notes.unreadable == ["https://texts.test/2"]
    assert notes.claims[0].evidence[0].speaker == "Narrator"
    assert notes.claims[0].evidence[-1].visit == "challenge"
    assert notes.stopped and saved
    page = render(notes)
    assert "No text for: The wardens fought." in page
    assert "Unchecked (from memory, not fact)" in page


async def test_the_deciding_model_recalls_and_chooses_and_the_other_reads():
    reading, deciding = [], []
    agent = Researcher(Shelf(), model(reading), lambda n: None, print, decide=model(deciding))
    notes = await agent.run("What happened?")
    assert [name for name, _ in deciding][0] == "Recall"
    assert {name for name, _ in deciding} == {"Recall", "Choice"}
    assert all("unread_titles" in d for name, d in deciding if name == "Choice")
    assert not any(name == "Recall" or "unread_titles" in d for name, d in reading)
    # A claim the splitter skips keeps its own words as its one fact.
    assert notes.claims[2].parts == ["A dragon burned the library."]
    # What the texts raised is split too.
    assert sum(name == "Split" for name, _ in reading) == 2


async def test_every_part_of_a_text_is_asked_about_every_claim():
    asked = []
    await Researcher(Shelf(), model(asked), lambda n: None, print).run("What happened?")
    extracts = [d for name, d in asked if name == "Extract" and "claims" in d]
    assert extracts and set(extracts[0]["claims"]) == {"1", "2", "3"}


def test_confirmed_needs_every_part_and_no_dispute():
    claim = Claim(number=1, text="A and B", parts=["A", "B"])
    quote = {"quote": "q", "title": "t", "url": "u", "read_on": "d"}
    assert claim.label == "unchecked"
    claim.evidence.append(Evidence(**quote, states=[1]))
    assert claim.label == "partly"
    claim.evidence.append(Evidence(**quote, states=[2]))
    assert claim.label == "confirmed"
    claim.evidence.append(Evidence(**quote, contradicts=[2]))
    assert claim.label == "partly"
    claim.evidence = [Evidence(**quote, contradicts=[1])]
    assert claim.label == "contradicted"
    assert render(Notes(question="q", claims=[claim])).count("## Contradicted") == 1


def test_a_quote_must_be_whole_words_from_the_page():
    page = plain("The sky cast down a great nail upon it.")
    assert locate("sky cast down a great NAIL", page) >= 0
    assert locate("ky cast down a great nai", page) == -1
    assert locate("a great nail", page) == -1
    assert len(parts_of("x" * 40_000)) == 3 and parts_of("short") == ["short"]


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


async def test_only_approved_sites_are_read(tmp_path):
    with pytest.raises(SourceRejected):
        LoreSites([site(address="https://some.fandom.com")], tmp_path)
    with pytest.raises(SourceRejected):
        LoreSites([site(address="http://texts.test")], tmp_path)
    sites = LoreSites([site()], tmp_path)
    with pytest.raises(SourceRejected):
        await sites.read(Entry("book", "Elsewhere", "https://other.test/books/1"))
