import type { Guide, Kind } from "@/features/search/model";

export const KICKERS: Record<Kind, string> = {
  summary: "Summary and cast",
  arc: "Arc",
  character: "Character",
};

/** Sections that tell events in order, drawn along a thread. */
const NARRATIVES = [
  "The story so far",
  "What happens",
  "Role in the story, arc by arc",
];
export const isNarrative = (heading: string) => NARRATIVES.includes(heading);

/** A story's name without its subtitle or bracketed note. */
export const shortStory = (story: string) =>
  story.split(/\s+[(\-−–—]/)[0].trim() || story;

/** The large title: a summary is headed by its story, other pages by their subject. */
export const pageTitle = (kind: Kind, story: string, subject: string) =>
  kind === "summary" ? shortStory(story) : subject;

export function readingMinutes(guide: Guide) {
  const text = [
    ...guide.sections.flatMap((s) => s.paragraphs.map((p) => p.text)),
    ...guide.cast.map((m) => m.text),
  ].join(" ");
  return Math.max(1, Math.round(text.split(/\s+/).length / 220));
}

/** The letters that stand for someone until there are pictures. */
export const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => [...word][0].toUpperCase())
    .join("");
