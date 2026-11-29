"""Check drafted sentences against the passages they were written from.

A sentence is removed only when two separate questions go against it. First, every
sentence is given its own verdict. Then, for each one judged unsupported, a second
call is asked to copy out the words that state it, and code confirms those words are
really in a passage and cover the sentence's figures. One small model answering one
question once removed many true sentences, sometimes every sentence of a section.
Neither question is proof: a page stays a draft.
"""

import json
import re

from pydantic import Field

from src.application.guide import GuideParagraph, GuideSource
from src.application.knowledge_presentation import Infer
from src.application.research_contracts import StructuredModel

# A copied span shorter than this many words proves little.
SPAN = 6
# Share of a sentence's longer words that the copied words must contain.
COVERED = 0.35
# Capitalised words that open sentences or number things, and name nobody.
NOT_NAMES = set(
    "a an the in on at of to by as for from with after before when while later during then "
    "although because since but and or if once upon following however meanwhile finally "
    "she he they it her his their this that these those there one two chapter episode arc "
    "season volume part".split()
)


class Verdict(StructuredModel):
    number: int
    supported: bool
    problem: str = Field(default="", max_length=600)


class Verdicts(StructuredModel):
    verdicts: list[Verdict] = Field(default_factory=list, max_length=80)


class Proof(StructuredModel):
    number: int
    quote: str = Field(default="", max_length=900)


class Proofs(StructuredModel):
    proofs: list[Proof] = Field(default_factory=list, max_length=80)


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    # A sentence ends at its punctuation, or at a quote closing just after it.
    ending = r"(?:(?<=[.!?])|(?<=[.!?][\"”])) +(?=[A-Z\"“])"
    for part in re.split(ending, text.strip()):
        # An initial or a title before a name does not end a sentence.
        if parts and re.search(r"\b(?:[A-Z]|Mr|Mrs|Ms|Dr|St|Sir|Lt|Capt)\.$", parts[-1]):
            parts[-1] += " " + part
        elif part:
            parts.append(part)
    return parts


def listing(sources: list[GuideSource], limit: int = 8000) -> dict[str, str]:
    return {str(s.number): f"[{s.heading[:100]}] {s.text[:limit]}" for s in sources}


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _names(text: str) -> list[str]:
    """Names in the order first mentioned."""
    found = (w.casefold() for w in re.findall(r"\b[A-Z]\w+", text))
    return list(dict.fromkeys(w for w in found if w not in NOT_NAMES))


def same_roles(sentence: str, quoted: list[str]) -> bool:
    """Whether the copied words could be about the same people doing the same things.

    The first person the sentence names has to be among them, and the first two it names
    have to come in the same order, which catches who and whom being swapped.
    """
    named = _names(sentence)[:2]
    if not named:
        return True
    if named[0] not in quoted:
        return False
    if len(named) < 2 or named[1] not in quoted:
        return True
    return quoted.index(named[0]) < quoted.index(named[1])


def proven(sentence: str, quote: str, sources: list[GuideSource]) -> int | None:
    """The passage holding these words, if they are real and speak to the sentence."""
    quoted = _words(quote)
    if len(quoted) < SPAN:
        return None
    told = {w for w in _words(sentence) if len(w) > 3}
    if told and len(told & set(quoted)) / len(told) < COVERED:
        return None
    if not same_roles(sentence, quoted):
        return None
    figures = set(re.findall(r"\d+", sentence))
    span = f" {' '.join(quoted)} "
    for source in sources:
        whole = f"{source.heading} {source.text}"
        # Figures may come from the heading, such as an episode's number.
        if span in f" {' '.join(_words(source.text))} " and figures <= set(
            re.findall(r"\d+", whole)
        ):
            return source.number
    return None


async def supported(
    paragraphs: list[GuideParagraph], sources: list[GuideSource], infer: Infer
) -> tuple[list[GuideParagraph], list[str]]:
    """The paragraphs and the sentences removed from them.

    ``sources`` is everything the writer was shown, so a sentence is not lost because
    its paragraph listed too few passages; a passage that proves one is then cited.
    """
    numbered: dict[int, tuple[int, str]] = {}
    for index, paragraph in enumerate(paragraphs):
        for sentence in sentences(paragraph.text):
            numbered[len(numbered) + 1] = (index, sentence)
    if not numbered:
        return [], []
    shown = listing(sources)
    reply = Verdicts.model_validate(
        await infer(
            "Check each numbered sentence of a draft against the sources. A sentence is "
            "supported when the sources state or clearly show it, however it is worded. "
            "It is not supported when a source says otherwise, when it gets who did what "
            "wrong, or when no source says it. Check each action in a sentence on its own, "
            "who does it and to whom: one wrong action makes the sentence unsupported. "
            "Give a verdict for every sentence, with the problem in a few words when it "
            "is not supported.\n"
            'Return only JSON: {"verdicts":[{"number":1,"supported":true,"problem":""}]}\n'
            + json.dumps(
                {"sentences": {str(n): s for n, (_i, s) in numbered.items()}, "sources": shown},
                ensure_ascii=False,
            ),
            Verdicts,
            "verification",
        )
    )
    doubted = {v.number: v.problem for v in reply.verdicts if not v.supported}
    doubted = {n: p for n, p in doubted.items() if n in numbered}
    extra: dict[int, set[int]] = {}
    if doubted:
        second = Proofs.model_validate(
            await infer(
                "For each numbered sentence, copy from the sources the exact words that "
                "state it: the same people doing the same things to the same people, at the "
                "same time. Copy one unbroken span of 6 to 60 words, letter for letter. "
                "Leave the quote empty when the sources do not say it or say something "
                "different, even if they discuss the same subject. A first reader's "
                "objection is given; decide for yourself.\n"
                'Return only JSON: {"proofs":[{"number":1,"quote":""}]}\n'
                + json.dumps(
                    {
                        "sentences": {
                            str(n): {"sentence": numbered[n][1], "objection": problem[:200]}
                            for n, problem in doubted.items()
                        },
                        "sources": shown,
                    },
                    ensure_ascii=False,
                ),
                Proofs,
                "verification",
            )
        )
        for proof in second.proofs:
            if proof.number in doubted:
                holder = proven(numbered[proof.number][1], proof.quote, sources)
                if holder is not None:
                    del doubted[proof.number]
                    extra.setdefault(numbered[proof.number][0], set()).add(holder)
    kept: list[GuideParagraph] = []
    for index, paragraph in enumerate(paragraphs):
        text = " ".join(s for n, (i, s) in numbered.items() if i == index and n not in doubted)
        if text:
            cites = [*paragraph.cites, *sorted(extra.get(index, set()) - set(paragraph.cites))]
            kept.append(GuideParagraph(text=text[:3000], cites=cites[:20]))
    return kept, [s for n, (_i, s) in numbered.items() if n in doubted]
