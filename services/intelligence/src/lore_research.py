"""Research one lore question from the command line (docs/lore-research-plan.md).

python -m src.lore_research <world> "<question>"

Needs library/_lore/<world>/sites.json naming the approved sites. Notes are saved after every
step; model replies and page texts are cached, so running it again continues where it stopped.
"""

import argparse
import asyncio
import hashlib
import sys
from pathlib import Path

from pydantic import TypeAdapter

from src.application.lore_agent import LORE_RULES, Notes, Researcher, render
from src.infrastructure.lore_sites import LoreSite, LoreSites
from src.infrastructure.story_builds import default_library
from src.infrastructure.story_pipeline import model_calls

# Recall and checking use one model; a site's text goes only to the model it was approved for.
MODEL = "gemini"
# A stronger one recalls and chooses texts; reading takes most calls and stays on the small one.
DECIDER = "gemini-3.5-flash"


def say(message: str) -> None:
    sys.stdout.write(message + "\n")
    sys.stdout.flush()


async def research(folder: Path, question: str) -> Path:
    listed = folder / "sites.json"
    sites = TypeAdapter(list[LoreSite]).validate_json(listed.read_text(encoding="utf-8-sig"))
    usable = [site for site in sites if site.cloud == MODEL]
    for site in sites:
        if site not in usable:
            say(f"Left out, not approved for {MODEL}: {site.address}")
    if not usable:
        raise SystemExit(f"No site in {listed} is approved for {MODEL}")
    key = hashlib.sha256(question.casefold().encode()).hexdigest()[:12]
    target = folder / f"{key}.notes.json"
    page = folder / f"{key}.notes.md"

    def save(notes: Notes) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        target.write_text(notes.model_dump_json(indent=1), encoding="utf-8")
        page.write_text(render(notes), encoding="utf-8")

    infer = model_calls(folder / "cache", True, say, rules=LORE_RULES, only=MODEL)
    decide = model_calls(
        folder / "cache", True, say, rules=LORE_RULES, only=MODEL, gemini_model=DECIDER
    )
    sources = LoreSites(usable, folder)
    try:
        await Researcher(sources, infer, save, say, decide=decide).run(question)
    finally:
        await sources.close()
    return page


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("world")
    parser.add_argument("question")
    parser.add_argument("--library", type=Path, default=default_library())
    arguments = parser.parse_args()
    if Path(arguments.world).name != arguments.world:
        parser.error("a world is named without path separators")
    folder = arguments.library / "_lore" / arguments.world
    say(f"Notes: {asyncio.run(research(folder, arguments.question))}")


if __name__ == "__main__":
    main()
