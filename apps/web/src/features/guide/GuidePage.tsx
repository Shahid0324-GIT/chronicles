"use client";
import { useEffect, useState } from "react";
import Link from "next/link";
import Motif from "@/features/article/Motif";
import { themeForUniverse, themeStyle } from "@/features/chronicle/design";
import { storyThemeStyle } from "@/features/theme/story-theme";
import {
  STATE_LABELS,
  call,
  type Guide,
  type GuideJob,
} from "@/features/search/model";
import { Art, Plate } from "./Art";
import GuideBody from "./GuideBody";
import {
  KICKERS,
  designOf,
  mainPicture,
  pageTitle,
  readingMinutes,
  shortStory,
} from "./model";

interface Answer {
  job: GuideJob;
  guide: Guide | null;
}

/** A page's progress while it is written, then the page in its story's own look. */
export default function GuidePage({ id }: { id: string }) {
  const [answer, setAnswer] = useState<Answer | null>(null),
    [error, setError] = useState(""),
    [shown, setShown] = useState(false),
    [round, setRound] = useState(0);
  const building = !answer || answer.job.state === "building";

  useEffect(() => {
    let live = true;
    const read = () =>
      call<Answer>(`/${id}`)
        .then((data) => {
          if (!live) return;
          setAnswer(data);
          setError("");
        })
        .catch((problem: Error) => live && setError(problem.message));
    void read();
    const timer = building ? setInterval(read, 4000) : undefined;
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [id, building, round]);

  const resume = () =>
    call<GuideJob>(`/${id}/resume`, {})
      .then((job) => {
        setAnswer({ job, guide: null });
        setRound((n) => n + 1);
      })
      .catch((problem: Error) => setError(problem.message));

  const job = answer?.job,
    guide = answer?.guide;
  const picture = job && mainPicture(job),
    banner = job?.pictures.banner;
  return (
    <div
      className="chronicle-shell new-story guide-page"
      style={job ? storyThemeStyle(job.theme) : themeStyle(themeForUniverse())}
      {...designOf(job)}
    >
      <div className="chronicle-atmosphere" aria-hidden="true" />
      {banner && (
        <div className="guide-banner" aria-hidden="true">
          <Art picture={banner} />
        </div>
      )}
      <header className="guide-hero">
        <div>
          <Link href="/">← New search</Link>
          {job && (
            <p className="guide-kicker">
              {KICKERS[job.kind]}
              {job.kind !== "summary" && ` · ${shortStory(job.story)}`}
              {guide && ` · ${readingMinutes(guide)} min read`}
            </p>
          )}
          <h1>
            {job
              ? pageTitle(job.kind, job.story, job.title)
              : "Opening the page"}
          </h1>
          {guide && (
            <p className="guide-lead">
              An AI draft from Wikipedia, not verified. Open a source number to
              check any paragraph.
            </p>
          )}
          {guide && !shown && (
            <div className="guide-gate">
              <p>
                Wikipedia describes events from the whole story, including late
                ones, and this page may too.
              </p>
              <button
                type="button"
                className="story-primary"
                onClick={() => setShown(true)}
              >
                Show the page
              </button>
            </div>
          )}
        </div>
        {job && picture ? (
          <Plate
            picture={picture}
            name={pageTitle(job.kind, job.story, job.title)}
          />
        ) : (
          <Motif kind={job?.theme.motif ?? "rings"} />
        )}
      </header>
      {error && (
        <p className="new-error" role="alert">
          {error}
        </p>
      )}
      {job && job.state !== "ready" && (
        <section className="new-card" aria-labelledby="guide-progress">
          <h2 id="guide-progress">{STATE_LABELS[job.state]}</h2>
          {job.state === "building" && (
            <p className="new-note">
              This can take several minutes on the free models. You can leave
              this page and come back.
            </p>
          )}
          {job.error && (
            <p className="new-error" role="alert">
              {job.error}
            </p>
          )}
          {(job.state === "failed" || job.state === "interrupted") && (
            <button type="button" className="story-primary" onClick={resume}>
              Try again
            </button>
          )}
          <ul className="new-log" aria-live="polite">
            {job.messages.slice(-14).map((message, index) => (
              <li key={`${index}-${message}`}>{message}</li>
            ))}
          </ul>
        </section>
      )}
      {job?.notice && job.state === "ready" && (
        <p className="new-error" role="status">
          {job.notice}
        </p>
      )}
      {job && guide && shown && (
        <>
          <GuideBody guide={guide} pictures={job.pictures} />
          {job?.state === "ready" && (
            <section className="new-card guide-again">
              <p className="new-note">
                Write the page again to pick up newer Wikipedia text or app
                fixes. Unchanged steps are reused.
              </p>
              <button type="button" onClick={resume}>
                Write it again
              </button>
            </section>
          )}
        </>
      )}
    </div>
  );
}
