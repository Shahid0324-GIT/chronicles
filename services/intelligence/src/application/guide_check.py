"""Check drafted sentences against the passages they were written from, and mend them.

One "is this supported?" question over a whole section passed inventions: a model asked to
approve twenty sentences, with nothing to show for it, approves them. So a sentence is now
questioned three ways, a few at a time:

1. a verdict on every sentence;
2. every claim in it, each needing words copied from a passage, which code looks up;
3. the parts a first reading finds no passage for, each then settled the same way.

A doubted sentence is rewritten from its passages, which keeps what is true. A rewrite is
accepted only if it brings in no word or figure of its own, which code checks, and then
passes a verdict; one refused is tried once more. Where there is no rewrite to accept, the
sentence stays as it was only when words proving it can be copied, and is removed otherwise.
None of this is proof: a page stays a draft.
"""

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace

from pydantic import Field

from src.application.guide import GuideParagraph, GuideSource
from src.application.knowledge_presentation import Infer
from src.application.research_contracts import StructuredModel

# Sentences questioned together. More per question lets inventions through again.
GROUP = 10
# Passages either side of the cited ones that are shown with them.
NEAR = 1
# Claims from which a reply with hardly any quotes counts as no answer.
UNANSWERED_FROM = 5
# Suspect parts settled in one call, and doubts passed on about one sentence.
SETTLED = 60
DOUBTS = 8
# Doubted sentences rewritten in one call, so a long section never overfills a reply.
REWRITTEN = 20
# Tries at rewriting a sentence before it must be proven as it stands.
ATTEMPTS = 2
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
# Words that carry no claim, so a rewrite may add them to hold a sentence together.
LINKING = set(
    "the a an and or but of to in on at by as for with from into onto over under after before "
    "when while then than that this these those their his her its they them he she it is are "
    "was were be been being who whom which where whose also only just still even more most "
    "both each all any some during through between against until once upon whether".split()
)


class Verdict(StructuredModel):
    number: int
    supported: bool
    problem: str = Field(default="", max_length=600)


class Verdicts(StructuredModel):
    verdicts: list[Verdict] = Field(default_factory=list, max_length=80)


class Claim(StructuredModel):
    claim: str = Field(max_length=400)
    quote: str = Field(default="", max_length=600)


class Claimed(StructuredModel):
    number: int
    claims: list[Claim] = Field(default_factory=list, max_length=40)


class Breakdown(StructuredModel):
    sentences: list[Claimed] = Field(default_factory=list, max_length=40)


class Additions(StructuredModel):
    number: int
    added: list[str] = Field(default_factory=list, max_length=12)


class Review(StructuredModel):
    sentences: list[Additions] = Field(default_factory=list, max_length=40)


class Suspect(StructuredModel):
    number: int
    verdict: str = Field(default="", max_length=20)
    quote: str = Field(default="", max_length=600)


class Suspects(StructuredModel):
    items: list[Suspect] = Field(default_factory=list, max_length=80)


class Rewritten(StructuredModel):
    number: int
    text: str = Field(default="", max_length=900)


class Rewrites(StructuredModel):
    sentences: list[Rewritten] = Field(default_factory=list, max_length=40)


class Proof(StructuredModel):
    number: int
    quote: str = Field(default="", max_length=900)


class Proofs(StructuredModel):
    proofs: list[Proof] = Field(default_factory=list, max_length=80)


@dataclass
class Checked:
    paragraphs: list[GuideParagraph]
    removed: list[str] = field(default_factory=list)
    # (as drafted, as it now reads)
    reworded: list[tuple[str, str]] = field(default_factory=list)


@dataclass(frozen=True)
class Sentence:
    paragraph: int
    text: str
    cites: tuple[int, ...]


Draft = dict[int, Sentence]


def sentences(text: str) -> list[str]:
    parts: list[str] = []
    # A sentence ends at its punctuation, or at a quote closing just after it.
    ending = r"(?:(?<=[.!?])|(?<=[.!?][\"”])) +(?=[A-Z\"“])"
    for part in re.split(ending, text.strip()):
        # An initial or a title before a name does not end a sentence, and neither
        # does punctuation inside a quoted title.
        if parts and (
            re.search(r"\b(?:[A-Z]|Mr|Mrs|Ms|Dr|St|Sir|Lt|Capt)\.$", parts[-1])
            or parts[-1].count('"') % 2
        ):
            parts[-1] += " " + part
        elif part:
            parts.append(part)
    return parts


def listing(sources: list[GuideSource], limit: int = 8000) -> dict[str, str]:
    return {str(s.number): f"[{s.heading[:100]}] {s.text[:limit]}" for s in sources}


def _words(text: str) -> list[str]:
    return re.findall(r"\w+", text.casefold())


def _plain(text: str) -> str:
    return " ".join(_words(text))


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


def proven(sentence: str, quote: str, sources: list[GuideSource]) -> list[int] | None:
    """The passages holding these words, if they are real and speak to the sentence.

    A sentence that joins two events may need a span for each, separated by ``|``.
    """
    spans = [words for words in (_words(part) for part in quote.split("|")) if words]
    if not spans or any(len(words) < SPAN for words in spans):
        return None
    quoted = [word for words in spans for word in words]
    told = {w for w in _words(sentence) if len(w) > 3}
    if told and len(told & set(quoted)) / len(told) < COVERED:
        return None
    if not same_roles(sentence, quoted):
        return None
    holders: dict[int, GuideSource] = {}
    for words in spans:
        span = f" {' '.join(words)} "
        found = [s for s in sources if span in f" {' '.join(_words(s.text))} "]
        if not found:
            return None
        holders[found[0].number] = found[0]
    # Figures may come from a heading, such as an episode's number.
    shown = " ".join(f"{s.heading} {s.text}" for s in holders.values())
    if not set(re.findall(r"\d+", sentence)) <= set(re.findall(r"\d+", shown)):
        return None
    return list(holders)


def _stem(word: str) -> str:
    """A word's opening letters without a common ending, so another form is not new."""
    return re.sub(r"(?<=\w{3})(?:ing|ed|es|s)$", "", word)[:5]


def brings_in(rewrite: str, original: str, sources: list[GuideSource]) -> list[str]:
    """Words and figures of a rewrite that neither the sentence nor a passage has."""
    known = f"{original} " + " ".join(f"{s.heading} {s.text}" for s in sources)
    stems = {_stem(w) for w in _words(known)}
    figures = set(re.findall(r"\d+", known))
    new = [
        w
        for w in re.findall(r"[^\W\d_]+", rewrite.casefold())
        if len(w) > 2 and w not in LINKING and _stem(w) not in stems
    ]
    return new + [f for f in re.findall(r"\d+", rewrite) if f not in figures]


def _quoted(quote: str, sources: list[GuideSource]) -> bool:
    """Whether the words are in one passage, allowing for a gap marked with an ellipsis."""
    pieces = [p for p in (_plain(part) for part in re.split(r"\.\.\.|…", quote)) if p]
    return bool(pieces) and any(
        all(piece in _plain(f"{s.heading} {s.text}") for piece in pieces) for s in sources
    )


def _near(draft: Draft, numbers: list[int], sources: list[GuideSource]) -> list[GuideSource]:
    """The passages some sentences cite, with their neighbours."""
    wanted = {c + d for n in numbers for c in draft[n].cites for d in range(-NEAR, NEAR + 1)}
    return sorted((s for s in sources if s.number in wanted), key=lambda s: s.number)


def _groups(
    draft: Draft, sources: list[GuideSource]
) -> Iterator[tuple[list[int], list[GuideSource]]]:
    numbers = list(draft)
    for start in range(0, len(numbers), GROUP):
        group = numbers[start : start + GROUP]
        yield group, _near(draft, group, sources)


def _ask(question: str, shape: str, data: object) -> str:
    return f"{question}\nReturn only JSON: {shape}\n" + json.dumps(data, ensure_ascii=False)


async def _verdicts(draft: Draft, sources: list[GuideSource], infer: Infer) -> dict[int, list[str]]:
    reply = Verdicts.model_validate(
        await infer(
            _ask(
                "Check each numbered sentence of a draft against the sources. A sentence is "
                "supported when the sources state or clearly show it, however it is worded. "
                "It is not supported when a source says otherwise, when it gets who did what "
                "wrong, or when no source says it. Check each action in a sentence on its "
                "own, who does it and to whom: one wrong action makes the sentence "
                "unsupported. Give a verdict for every sentence, with the problem in a few "
                "words when it is not supported.",
                '{"verdicts":[{"number":1,"supported":true,"problem":""}]}',
                {
                    "sentences": {str(n): s.text for n, s in draft.items()},
                    "sources": listing(sources),
                },
            ),
            Verdicts,
            "verification",
        )
    )
    return {v.number: [v.problem] for v in reply.verdicts if not v.supported and v.number in draft}


async def _claims(
    draft: Draft, numbers: list[int], shown: list[GuideSource], infer: Infer
) -> list[tuple[int, Claim]]:
    reply = Breakdown.model_validate(
        await infer(
            _ask(
                "Break each numbered sentence into every separate thing it claims, "
                "including each description, cause, result, time, number and name. For "
                'each claim copy into "quote" the words of one passage that state it, '
                "letter for letter. Leave the quote empty when no passage states it, or "
                "states it differently, even if you know it from elsewhere.",
                '{"sentences":[{"number":1,"claims":[{"claim":"","quote":""}]}]}',
                {
                    "sentences": {str(n): draft[n].text for n in numbers},
                    "passages": listing(shown),
                },
            ),
            Breakdown,
            "verification",
        )
    )
    return [
        (item.number, claim)
        for item in reply.sentences
        if item.number in numbers
        for claim in item.claims
    ]


async def _unquoted_claims(
    draft: Draft, sources: list[GuideSource], infer: Infer
) -> dict[int, list[str]]:
    """Claims for which no passage words were found."""
    found: dict[int, list[str]] = {}
    for numbers, shown in _groups(draft, sources):
        answers = await _claims(draft, numbers, shown, infer)
        quoted = sum(_quoted(claim.quote, shown) for _n, claim in answers)
        if len(numbers) > 1 and len(answers) >= UNANSWERED_FROM and quoted < len(answers) / 5:
            # Claims listed with next to no quotes mean the question went unanswered,
            # not that a whole group of sentences was invented. Ask about fewer at once.
            half = len(numbers) // 2
            answers = []
            for part in (numbers[:half], numbers[half:]):
                answers += await _claims(draft, part, _near(draft, part, sources), infer)
        for number, claim in answers:
            if not _quoted(claim.quote, _near(draft, numbers, sources)):
                found.setdefault(number, []).append(claim.claim)
    return found


async def _unsettled_parts(
    draft: Draft, sources: list[GuideSource], infer: Infer
) -> dict[int, list[str]]:
    """Parts a first reading found no passage for, and a second could not settle."""
    suspects: list[tuple[int, str]] = []
    for numbers, shown in _groups(draft, sources):
        reply = Review.model_validate(
            await infer(
                _ask(
                    "You are checking a draft against the passages it was written from. "
                    "Take each numbered sentence apart and compare every detail with the "
                    "passages: who does what to whom, descriptions, causes, results, times, "
                    'numbers and names. Copy into "added" each shortest part of the sentence '
                    "that the passages do not state, or state differently. Wording that only "
                    "rephrases a passage is not added. Something you know from elsewhere is "
                    "still added when no passage here says it. Answer for every sentence, "
                    'with "added": [] when nothing is.',
                    '{"sentences":[{"number":1,"added":[""]}]}',
                    {
                        "sentences": {str(n): draft[n].text for n in numbers},
                        "passages": listing(shown),
                    },
                ),
                Review,
                "verification",
            )
        )
        for item in reply.sentences:
            if item.number in numbers:
                whole = _plain(draft[item.number].text)
                suspects += [
                    (item.number, part)
                    for part in item.added
                    if _plain(part) and _plain(part) in whole
                ]
    found: dict[int, list[str]] = {}
    for start in range(0, len(suspects), SETTLED):
        batch = suspects[start : start + SETTLED]
        shown = _near(draft, [n for n, _part in batch], sources)
        answers = Suspects.model_validate(
            await infer(
                _ask(
                    "A first reader suspects that each numbered part of a draft sentence is "
                    'not in the passages. Settle each one. Answer "same" when a passage says '
                    "the same thing about the same people, in these or other words, and copy "
                    'those passage words into "quote". Answer "added" when no passage says '
                    "it, when a passage says it of someone else, or when it gives a reason, "
                    "result, description, number or name that no passage gives. A part you "
                    "know to be true from elsewhere is still added.",
                    '{"items":[{"number":1,"verdict":"same","quote":""}]}',
                    {
                        "parts": {
                            str(i): {"sentence": draft[n].text, "part": part}
                            for i, (n, part) in enumerate(batch, 1)
                        },
                        "passages": listing(shown),
                    },
                ),
                Suspects,
                "verification",
            )
        )
        settled = {
            item.number
            for item in answers.items
            if item.verdict.casefold() == "same" and _quoted(item.quote, shown)
        }
        for i, (number, part) in enumerate(batch, 1):
            if i not in settled:
                found.setdefault(number, []).append(part)
    return found


async def _rewrite(
    draft: Draft, doubts: dict[int, list[str]], sources: list[GuideSource], infer: Infer
) -> dict[int, str]:
    """New wordings that bring in nothing of their own, for the doubted sentences."""
    shown = _near(draft, list(doubts), sources)
    reply = Rewrites.model_validate(
        await infer(
            _ask(
                "Each numbered sentence of a draft may say more than the passages do; "
                "'doubts' lists the parts nothing was found to support. Rewrite each so "
                "that all of it is stated by the passages: keep everything the passages do "
                "say, correct who did what to whom, and remove the rest without putting "
                "anything in its place. A doubt that a passage does support stays. Keep "
                "the draft's own words wherever the passages support them. Each result "
                "must be a complete sentence that says who acts and stands on its own "
                "once the rest is gone, never with an ellipsis. Return an empty text only "
                "when nothing in the sentence is supported.",
                '{"sentences":[{"number":1,"text":""}]}',
                {
                    "sentences": {
                        str(n): {"sentence": draft[n].text, "doubts": doubts[n][:DOUBTS]}
                        for n in doubts
                    },
                    "passages": listing(shown),
                },
            ),
            Rewrites,
            "verification",
        )
    )
    accepted: dict[int, str] = {}
    for item in reply.sentences:
        text = item.text.strip()
        if item.number in doubts and text and text != draft[item.number].text:
            # Opening in lower case marks what is left of a cut sentence, and ellipses
            # mark copied pieces stitched together. Neither is a sentence.
            broken = text[0].islower() or "..." in text or "…" in text
            if not broken and not brings_in(text, draft[item.number].text, shown):
                accepted[item.number] = text
    return accepted


async def _mend(
    draft: Draft, doubts: dict[int, list[str]], sources: list[GuideSource], infer: Infer
) -> dict[int, str]:
    """Rewrites that also pass a verdict, trying again once with its objection.

    A mended sentence can join its own words wrongly, which no word check would see.
    """
    accepted: dict[int, str] = {}
    waiting = dict(doubts)
    for _attempt in range(ATTEMPTS):
        numbers = list(waiting)
        offered: dict[int, str] = {}
        for start in range(0, len(numbers), REWRITTEN):
            batch = {n: waiting[n] for n in numbers[start : start + REWRITTEN]}
            offered |= await _rewrite(draft, batch, sources, infer)
        if not offered:
            break
        mended = {n: replace(draft[n], text=text) for n, text in offered.items()}
        objections = await _verdicts(mended, sources, infer)
        accepted |= {n: text for n, text in offered.items() if n not in objections}
        # The newest objection goes first, so it is among the doubts passed on.
        waiting = {
            n: [f"A rewrite '{offered[n]}' was refused: {found[0]}", *waiting[n]]
            for n, found in objections.items()
        }
        if not waiting:
            break
    return accepted


async def _prove(
    draft: Draft, doubts: dict[int, list[str]], sources: list[GuideSource], infer: Infer
) -> dict[int, list[int]]:
    """For doubted sentences, the passages that hold words stating them, if any do."""
    reply = Proofs.model_validate(
        await infer(
            _ask(
                "For each numbered sentence, copy from the sources the exact words that "
                "state it: the same people doing the same things to the same people, at the "
                "same time. Copy one unbroken span of 6 to 60 words, letter for letter. "
                "When the sentence joins things told in different places, copy one such "
                'span for each, separated by " | ". '
                "Leave the quote empty when the sources do not say it or say something "
                "different, even if they discuss the same subject. A first reader's "
                "objection is given; decide for yourself.",
                '{"proofs":[{"number":1,"quote":""}]}',
                {
                    "sentences": {
                        str(n): {"sentence": draft[n].text, "objection": "; ".join(doubts[n])[:200]}
                        for n in doubts
                    },
                    "sources": listing(sources),
                },
            ),
            Proofs,
            "verification",
        )
    )
    held: dict[int, list[int]] = {}
    for proof in reply.proofs:
        if proof.number in doubts:
            holders = proven(draft[proof.number].text, proof.quote, sources)
            if holders is not None:
                held[proof.number] = holders
    return held


async def supported(
    paragraphs: list[GuideParagraph], sources: list[GuideSource], infer: Infer
) -> Checked:
    """The paragraphs as their passages support them, with what was changed.

    ``sources`` is everything the writer was shown, so a sentence is not lost because
    its paragraph listed too few passages; a passage that proves one is then cited.
    """
    draft: Draft = {}
    for index, paragraph in enumerate(paragraphs):
        for text in sentences(paragraph.text):
            draft[len(draft) + 1] = Sentence(index, text, tuple(paragraph.cites))
    if not draft:
        return Checked([])
    doubts: dict[int, list[str]] = {}
    for question in (_verdicts, _unsettled_parts, _unquoted_claims):
        for number, found in (await question(draft, sources, infer)).items():
            doubts[number] = list(dict.fromkeys([*doubts.get(number, []), *found]))
    doubts = dict(sorted(doubts.items()))
    rewritten = await _mend(draft, doubts, sources, infer)
    left = {n: d for n, d in doubts.items() if n not in rewritten}
    held = await _prove(draft, left, sources, infer) if left else {}
    removed = {n for n in left if n not in held}

    kept: list[GuideParagraph] = []
    for index, paragraph in enumerate(paragraphs):
        mine = [n for n, s in draft.items() if s.paragraph == index]
        text = " ".join(rewritten.get(n, draft[n].text) for n in mine if n not in removed)
        if text:
            proving = {number for n in mine for number in held.get(n, [])}
            extra = sorted(proving - set(paragraph.cites))
            kept.append(GuideParagraph(text=text[:3000], cites=[*paragraph.cites, *extra][:20]))
    return Checked(
        kept,
        [draft[n].text for n in sorted(removed)],
        [(draft[n].text, rewritten[n]) for n in sorted(rewritten)],
    )
