import { describe, expect, it } from "vitest";
import {
  initials,
  isNarrative,
  mainPicture,
  pageTitle,
  storyNamed,
} from "@/features/guide/model";
import {
  canBuild,
  chosenLinks,
  type GuideJob,
  guidePath,
  isWikipediaPage,
  type Intent,
} from "@/features/search/model";

describe("story pages", () => {
  it("heads a summary with its story and other pages with their subject", () => {
    const story = "Lantern Marsh − The Long Night";
    expect(pageTitle("summary", story, "Summary and cast")).toBe(
      "Lantern Marsh",
    );
    expect(pageTitle("character", story, "Wren")).toBe("Wren");
    expect(isNarrative("What happens")).toBe(true);
    expect(isNarrative("Personality")).toBe(false);
    expect(initials("Wren of the Marsh")).toBe("WO");
  });
});

describe("story pictures", () => {
  const shot = (name: string) => ({
    url: `https://s4.anilist.co/${name}.png`,
    page: "https://anilist.co/x",
    credit: "AniList" as const,
  });
  const job = (kind: GuideJob["kind"], story: string) =>
    ({
      kind,
      story,
      pictures: { cover: shot("cover"), subject: shot("face") },
    }) as GuideJob;

  it("pictures a character by their portrait and a story by its cover", () => {
    expect(mainPicture(job("character", "Lantern Marsh"))?.url).toContain(
      "face",
    );
    expect(mainPicture(job("arc", "Lantern Marsh"))?.url).toContain("cover");
  });

  it("recognises a saved story in the words typed", () => {
    const saved = [job("arc", "Lantern Marsh − The Long Night")];
    expect(storyNamed("who is Wren in lantern-marsh", saved)).toBe(saved[0]);
    expect(storyNamed("glass orchard", saved)).toBeUndefined();
    expect(storyNamed("", saved)).toBeUndefined();
  });
});

describe("search requests", () => {
  it("forwards only the guide paths", () => {
    expect(guidePath([], "POST")).toBe("/api/guides");
    expect(guidePath(["understand"], "POST")).toBe("/api/guides/understand");
    expect(guidePath(["lantern-marsh-wren-1a2b3c4d"], "GET")).toBe(
      "/api/guides/lantern-marsh-wren-1a2b3c4d",
    );
    expect(guidePath(["a-page", "resume"], "POST")).toBe(
      "/api/guides/a-page/resume",
    );
    for (const parts of [[".."], ["a-page", "delete"], ["a page"]])
      expect(guidePath(parts, "POST")).toBeNull();
    expect(guidePath(["a-page", "resume"], "GET")).toBeNull();
  });

  it("never builds a whole story, and needs a name for an arc or character", () => {
    const asked = (part: Partial<Intent>): Intent => ({
      kind: "summary",
      story: "Lantern Marsh",
      subject: "",
      wikipedia_title: "",
      ...part,
    });
    expect(canBuild(asked({}))).toBe(true);
    expect(canBuild(asked({ kind: "story" }))).toBe(false);
    expect(canBuild(asked({ kind: "unclear" }))).toBe(false);
    expect(canBuild(asked({ kind: "character" }))).toBe(false);
    expect(canBuild(asked({ kind: "character", subject: "Wren" }))).toBe(true);
    expect(canBuild(asked({ story: " " }))).toBe(false);
  });

  it("accepts only Wikipedia page links", () => {
    expect(isWikipediaPage("")).toBe(true);
    expect(isWikipediaPage("https://ja.wikipedia.org/wiki/Lamp")).toBe(true);
    expect(isWikipediaPage("https://de.wikipedia.org/wiki/Lamp")).toBe(false);
    expect(isWikipediaPage("https://wiki.example.org/wiki/Lamp")).toBe(false);
  });
});

describe("added pages", () => {
  it("joins ticked and typed pages up to the limit", () => {
    const ticked = ["https://a.example/1"];
    expect(
      chosenLinks("https://b.example/2\nhttps://a.example/1", ticked),
    ).toEqual(["https://a.example/1", "https://b.example/2"]);
    expect(chosenLinks("not a link", ticked)).toBeNull();
    const many = [1, 2, 3, 4, 5, 6].map((n) => `https://a.example/${n}`);
    expect(chosenLinks("", many)).toHaveLength(6);
    expect(chosenLinks("https://b.example/7", many)).toBeNull();
  });
});
