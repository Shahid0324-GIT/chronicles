"use client";
import { Fragment, useState } from "react";
import Link from "next/link";
import {
  LANGUAGE_NAMES,
  type Guide,
  type GuideSource,
  type Pictures,
} from "@/features/search/model";
import { Art } from "./Art";
import { initials, isAdded, isNarrative } from "./model";

const CAST = [
  ["main", "Main cast"],
  ["supporting", "Supporting cast"],
] as const;

/** The written page: a contents rail beside its sections, cast and sources. */
export default function GuideBody({
  guide,
  pictures,
}: {
  guide: Guide;
  pictures: Pictures;
}) {
  const portraits = pictures.cast;
  const sources = new Map(guide.sources.map((s) => [s.number, s]));
  const pages = [...new Map(guide.sources.map((s) => [s.url, s])).values()];
  const translated = guide.sources.some((s) => s.original);
  // Sections the sources say nothing on are named once, not shown as blanks.
  const written = guide.sections.filter((s) => s.paragraphs.length > 0);
  const missing = guide.sections
    .filter((s) => s.paragraphs.length === 0)
    .map((s) => s.heading);
  return (
    <div className="guide-layout">
      <nav aria-label="On this page" className="guide-contents">
        <p>On this page</p>
        {written.map((s, index) => (
          <a key={s.heading} href={`#part-${index}`}>
            {s.heading}
          </a>
        ))}
        {guide.cast.length > 0 && <a href="#cast">Cast</a>}
        <a href="#sources">Sources</a>
      </nav>
      <article className="guide-body">
        {translated && (
          <p className="new-note">
            Some sources were machine translated from Japanese or Chinese. The
            original is shown beside each translation.
          </p>
        )}
        {written.map((section, index) => (
          <Fragment key={section.heading}>
            {index > 0 && pictures.scenes[index - 1] && (
              <figure className="guide-scene">
                <Art picture={pictures.scenes[index - 1]} />
                <figcaption>
                  <a
                    href={pictures.scenes[index - 1].page}
                    rel="noreferrer"
                    target="_blank"
                  >
                    Picture: {pictures.scenes[index - 1].credit}
                  </a>
                </figcaption>
              </figure>
            )}
            <section
              id={`part-${index}`}
              className={
                isNarrative(section.heading)
                  ? "guide-thread"
                  : isAdded(section.heading)
                    ? "guide-added"
                    : ""
              }
            >
              {isAdded(section.heading) && (
                <p className="guide-badge">Not in the original work</p>
              )}
              <h2>{section.heading}</h2>
              <div className={index === 0 ? "guide-opening" : "guide-text"}>
                {section.paragraphs.map((p, n) => (
                  <Cited
                    key={n}
                    text={p.text}
                    cites={p.cites}
                    sources={sources}
                    people={pictures.inline[`${section.heading}:${n}`]}
                  />
                ))}
              </div>
            </section>
          </Fragment>
        ))}
        {missing.length > 0 && (
          <p className="new-note guide-missing">
            Not found in the pages that were read: {missing.join(", ")}. Adding
            another page to your search may fill these in.
          </p>
        )}
        {CAST.map(([role, heading]) => {
          const members = guide.cast.filter((m) => m.role === role);
          if (!members.length) return null;
          return (
            <section key={role} id={role === "main" ? "cast" : undefined}>
              <h2>{heading}</h2>
              <ul className={`guide-cast ${role}`}>
                {members.map((member) => (
                  <li key={member.name}>
                    {portraits[member.name] ? (
                      <a
                        className="guide-face"
                        href={portraits[member.name].page}
                        rel="noreferrer"
                        target="_blank"
                        title={`Picture: ${portraits[member.name].credit}`}
                      >
                        <Art
                          picture={portraits[member.name]}
                          alt={member.name}
                        />
                      </a>
                    ) : (
                      <span className="guide-face" aria-hidden="true">
                        {initials(member.name)}
                      </span>
                    )}
                    <h3>{member.name}</h3>
                    <Cited
                      text={member.text}
                      cites={member.cites}
                      sources={sources}
                    />
                    <Link
                      href={{
                        pathname: "/",
                        query: { character: member.name, story: guide.story },
                      }}
                    >
                      More about {member.name} →
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
          );
        })}
        <footer id="sources">
          <h2>Sources</h2>
          <ul>
            {pages.map((page) => (
              <li key={page.url}>
                <a href={page.url} rel="noreferrer" target="_blank">
                  {page.title}
                </a>{" "}
                {page.language === "web" ? (
                  <>(added by you; licence not stated)</>
                ) : (
                  <>
                    ({LANGUAGE_NAMES[page.language] ?? page.language} Wikipedia,{" "}
                    <a href={page.licence} rel="noreferrer" target="_blank">
                      licence
                    </a>
                    )
                  </>
                )}
              </li>
            ))}
          </ul>
          <p className="new-note">
            Text adapted from Wikipedia contributors
            {translated ? ", with machine translation" : ""}, under its licence.
          </p>
          {guide.notes.length > 0 && (
            <details>
              <summary>{guide.notes.length} checking notes</summary>
              <ul>
                {guide.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </details>
          )}
        </footer>
      </article>
    </div>
  );
}

function Cited({
  text,
  cites,
  sources,
  people,
}: {
  text: string;
  cites: number[];
  sources: Map<number, GuideSource>;
  people?: Pictures["inline"][string];
}) {
  const [open, setOpen] = useState<number | null>(null);
  const source = open === null ? undefined : sources.get(open);
  return (
    <div className="guide-paragraph">
      {people && (
        <div className="guide-people">
          {people.map((person) => (
            <figure key={person.name}>
              <a
                href={person.picture.page}
                rel="noreferrer"
                target="_blank"
                title={`Picture: ${person.picture.credit}`}
              >
                <Art picture={person.picture} alt={person.name} />
              </a>
              <figcaption>{person.name}</figcaption>
            </figure>
          ))}
        </div>
      )}
      <p>
        {text}{" "}
        {cites.map((number) => (
          <button
            key={number}
            type="button"
            aria-expanded={open === number}
            aria-label={`Source ${number}`}
            onClick={() => setOpen(open === number ? null : number)}
          >
            {number}
          </button>
        ))}
      </p>
      {source && (
        <aside aria-label={`Source ${source.number}`}>
          <strong>
            <a href={source.url} rel="noreferrer" target="_blank">
              {source.title}
            </a>
            {source.heading && ` · ${source.heading}`}
          </strong>
          <p>{source.text}</p>
          {source.original && (
            <>
              <small>
                Original {LANGUAGE_NAMES[source.language] ?? source.language}
              </small>
              <p lang={source.language}>{source.original}</p>
            </>
          )}
        </aside>
      )}
    </div>
  );
}
