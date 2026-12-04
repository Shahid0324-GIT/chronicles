"""Word search over the saved texts. No model is involved, so searching costs nothing."""

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass

from src.application.lore_agent import Entry, Page

PASSAGE = 1_400
PER_TEXT = 2
# Words too common to tell one passage from another.
COMMON = frozenset(
    "the a an and or of to in on at is are was were be been it its this that these those "
    "with for from by as he she they them his her their you your we our i my me not no but "
    "what who why how when where did do does had has have".split()
)


@dataclass(frozen=True)
class Passage:
    id: str
    title: str
    kind: str
    url: str
    read_on: str
    text: str


def words(text: str) -> list[str]:
    return [w for w in re.findall(r"\w+", text.casefold()) if len(w) > 1 and w not in COMMON]


def passages(entry: Entry, page: Page) -> list[Passage]:
    """The text cut at line ends into pieces small enough to send a dozen at once."""
    pieces: list[str] = []
    current = ""
    for line in page.text.split("\n"):
        while len(line) > PASSAGE:
            pieces += [current] if current else []
            current = ""
            cut = line.rfind(" ", 0, PASSAGE) + 1 or PASSAGE
            pieces.append(line[:cut])
            line = line[cut:]
        if current and len(current) + len(line) > PASSAGE:
            pieces.append(current)
            current = ""
        current = f"{current}\n{line}" if current else line
    pieces += [current] if current.strip() else []
    key = hashlib.sha256(page.url.encode()).hexdigest()[:8]
    return [
        Passage(f"{key}:{number}", entry.title, entry.kind, page.url, page.read_on, piece.strip())
        for number, piece in enumerate(pieces)
    ]


class Library:
    """Passages ranked by how rare and how frequent the searched words are in them (BM25)."""

    def __init__(self, texts: list[tuple[Entry, Page]]) -> None:
        self.passages: list[Passage] = []
        seen: set[str] = set()
        for entry, page in texts:
            for passage in passages(entry, page):
                # Pages repeat menus and boilerplate; one copy is enough.
                if passage.text not in seen:
                    seen.add(passage.text)
                    self.passages.append(passage)
        self.texts = len(texts)
        self.counts = [Counter(words(f"{p.title} {p.text}")) for p in self.passages]
        self.lengths = [sum(c.values()) for c in self.counts]
        self.average = sum(self.lengths) / max(1, len(self.lengths))
        self.holding: dict[str, list[int]] = {}
        for number, counts in enumerate(self.counts):
            for word in counts:
                self.holding.setdefault(word, []).append(number)

    def search(self, query: str, most: int, skip: set[str]) -> list[Passage]:
        """The best unread passages, at most two from any one text."""
        scores: dict[int, float] = {}
        for word in dict.fromkeys(words(query)):
            found = self.holding.get(word, [])
            if not found:
                continue
            rarity = math.log(1 + (len(self.passages) - len(found) + 0.5) / (len(found) + 0.5))
            for number in found:
                times = self.counts[number][word]
                size = 1.2 * (0.25 + 0.75 * self.lengths[number] / self.average)
                score = rarity * times * 2.2 / (times + size)
                scores[number] = scores.get(number, 0.0) + score
        chosen: list[Passage] = []
        used: Counter[str] = Counter()
        for number in sorted(scores, key=lambda n: -scores[n]):
            passage = self.passages[number]
            if passage.id in skip or used[passage.url] >= PER_TEXT:
                continue
            used[passage.url] += 1
            chosen.append(passage)
            if len(chosen) == most:
                break
        return chosen
