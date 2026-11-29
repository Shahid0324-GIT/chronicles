"use client";
import { useState } from "react";
import {
  canBuild,
  call,
  MAX_LINKS,
  type Candidate,
  type Intent,
} from "./model";

/** Ask the researcher for more pages, then tick the ones to read. */
export default function FindPages({
  intent,
  ticked,
  onTick,
}: {
  intent: Intent;
  ticked: string[];
  onTick: (links: string[]) => void;
}) {
  const [pages, setPages] = useState<Candidate[] | null>(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState("");

  const find = async () => {
    setBusy(true);
    setError("");
    try {
      const found = await call<{ pages: Candidate[] }>("/research", {
        kind: intent.kind,
        story: intent.story.trim(),
        subject: intent.kind === "summary" ? "" : intent.subject.trim(),
      });
      setPages(found.pages);
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : "Search failed.");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="find-pages">
      <button
        type="button"
        disabled={busy || !canBuild(intent)}
        onClick={() => void find()}
      >
        {busy ? "Searching the web…" : "Find more pages"}
      </button>
      <p className="new-note">
        Wikipedia is always read. This searches for more detail, sending the
        story and subject names to Groq’s web search.
      </p>
      {error && (
        <p className="new-error" role="alert">
          {error}
        </p>
      )}
      {pages && (
        <>
          <p className="new-note" role="status">
            {pages.some((p) => p.allowed)
              ? "Tick pages whose terms allow automated reading and this use. Only their crawl rules have been checked."
              : "No page was found whose site allows reading it."}
          </p>
          <ul className="find-list">
            {pages.map((page) => (
              <li key={page.url}>
                <input
                  type="checkbox"
                  id={page.url}
                  disabled={
                    !page.allowed ||
                    (!ticked.includes(page.url) && ticked.length >= MAX_LINKS)
                  }
                  checked={ticked.includes(page.url)}
                  onChange={(e) =>
                    onTick(
                      e.target.checked
                        ? [...ticked, page.url]
                        : ticked.filter((link) => link !== page.url),
                    )
                  }
                />
                <div>
                  <label htmlFor={page.url}>{page.title}</label>
                  <small>
                    {page.site}
                    {!page.allowed && ` · not used: ${page.reason}`}
                  </small>
                </div>
                <a href={page.url} rel="noreferrer" target="_blank">
                  Open
                </a>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}
