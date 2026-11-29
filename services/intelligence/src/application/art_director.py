"""The art director: decide how one story's pages are laid out and decorated.

A model chooses from a fixed set of designs, so every choice is one the screens can draw
and `story_theme.palette` keeps readable. It works from the story's opening and from what
the illustrator found.
"""

import hashlib
import json
from typing import Literal

from src.application.knowledge_presentation import Infer
from src.application.research_contracts import InferenceFailure
from src.application.story_theme import StoryTheme, fallback_theme, palette

Hero = Literal["banner", "split", "poster"]
Shape = Literal["soft", "sharp", "ornate"]
Ambience = Literal["aurora", "stars", "grid", "paper", "rays"]
Thread = Literal["knots", "diamonds", "numerals"]

CHOICES = (
    "mode (dark or light), ground (the background colour), accent and second (two vivid "
    "colours that suit it) as #rrggbb. "
    "style for headings: epic, storybook, gothic, scifi, playful or modern. "
    "motif for drawn artwork: stars, branches, waves, peaks, embers or rings. "
    "hero, the opening: banner (wide artwork behind the title; calm and cinematic), "
    "split (a large portrait beside the title; character driven) or poster (centred, "
    "huge title; loud adventure). "
    "shape: soft (rounded, gentle), sharp (square edges, hard shadows; action, science "
    "fiction) or ornate (double frames; history, magic, mystery). "
    "ambience, the background: aurora (soft glows), stars (night sky), grid (technology, "
    "cities), paper (old books, folk tales) or rays (sunburst; bright adventure). "
    "thread, how events are numbered: knots, diamonds or numerals (very large figures)."
)


class ArtDirection(StoryTheme):
    hero: Hero = "banner"
    shape: Shape = "soft"
    ambience: Ambience = "aurora"
    thread: Thread = "knots"


def colours(direction: ArtDirection) -> dict[str, str]:
    """Everything the screens need to draw a story, with colours made readable."""
    return {
        **palette(direction),
        "hero": direction.hero,
        "shape": direction.shape,
        "ambience": direction.ambience,
        "thread": direction.thread,
    }


def fallback_direction(slug: str) -> ArtDirection:
    """A steady design for a story with none yet, different from story to story."""
    seed = hashlib.sha256(f"direction:{slug}".encode()).digest()
    heroes: tuple[Hero, ...] = ("banner", "split", "poster")
    shapes: tuple[Shape, ...] = ("soft", "sharp", "ornate")
    ambiences: tuple[Ambience, ...] = ("aurora", "stars", "grid", "paper", "rays")
    threads: tuple[Thread, ...] = ("knots", "diamonds", "numerals")
    return ArtDirection(
        **fallback_theme(slug).model_dump(),
        hero=heroes[seed[0] % 3],
        shape=shapes[seed[1] % 3],
        ambience=ambiences[seed[2] % 5],
        thread=threads[seed[3] % 3],
    )


async def direct(
    story: str, opening: str, genres: list[str], colour: str, infer: Infer
) -> ArtDirection | None:
    try:
        return ArtDirection.model_validate(
            await infer(
                "You are the art director for a website about one story. Design its pages "
                "so a fan recognises its world at once, and so it looks unlike pages for a "
                "story of another mood. Choose: " + CHOICES + " Prefer rich, clear colours "
                "over grey or muddy green ones; the cover colour is a hint.\n"
                'Return only JSON: {"mode":"dark","ground":"#101030","accent":"#ffc857",'
                '"second":"#6cb8ff","style":"epic","motif":"stars","hero":"banner",'
                '"shape":"soft","ambience":"aurora","thread":"knots"}\n'
                + json.dumps(
                    {
                        "story": story,
                        "genres": genres[:8],
                        "cover_colour": colour,
                        "opening": opening[:700],
                    },
                    ensure_ascii=False,
                ),
                ArtDirection,
                "presentation",
            )
        )
    except InferenceFailure:
        return None
