import type { Guide, GuideJob, Kind } from "@/features/search/model";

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
  "Moments from the episodes",
];
export const isNarrative = (heading: string) => NARRATIVES.includes(heading);

/** The section for what a screen adaptation added; the writer gives it this name. */
export const isAdded = (heading: string) =>
  heading === "Anime original: how it differs";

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

/** A character is pictured by their portrait, anything else by the cover. */
export const mainPicture = (job: GuideJob) =>
  (job.kind === "character" && job.pictures.subject) || job.pictures.cover;

/** The saved story a few typed words name, so the screen can take its look. */
export function storyNamed(words: string, jobs: GuideJob[]) {
  const plain = (text: string) =>
    text.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, "");
  const typed = plain(words);
  return jobs.find((job) => {
    const name = plain(shortStory(job.story));
    return name.length > 2 && typed.includes(name);
  });
}

/** The attributes designs.css draws a story's layout from. */
export const designOf = (job?: GuideJob) => ({
  "data-motif": job?.theme.motif,
  "data-hero": job?.theme.hero,
  "data-shape": job?.theme.shape,
  "data-ambience": job?.theme.ambience,
  "data-thread": job?.theme.thread,
});

/** The letters that stand for someone who has no picture. */
export const initials = (name: string) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((word) => [...word][0].toUpperCase())
    .join("");
