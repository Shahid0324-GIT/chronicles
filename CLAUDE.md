# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

@AGENTS.md

The imported `AGENTS.md` holds the product rules, source permissions, git workflow and the full
check commands. Its phase sections are history: where they disagree with "Current direction",
"New story builds" or "Search and guide pages", the latter describe the app. Commits and pushes
follow its "Git workflow preference" section; deployment is out of scope.

Before editing `apps/web`, read `apps/web/AGENTS.md`: this Next.js version differs from older
ones, and its guides are in `apps/web/node_modules/next/dist/docs/`.

## Commands

The shell is Windows PowerShell. Installation and `.env` keys are in `README.md`. Search pages
need `AI_CLOUD_CONTENT_ALLOWED=true` there, and no database.

Run from the repository root (`.claude/launch.json` defines the same two servers as `api` and
`web`):

```powershell
.\.venv\Scripts\python -m uvicorn src.main:app --app-dir services/intelligence --host 127.0.0.1 --port 8000
```

```powershell
npm run dev --prefix apps/web
```

The API starts without `--reload`: restart it after backend changes.

One backend test, from `services/intelligence` (pytest and mypy are configured there):

```powershell
..\..\.venv\Scripts\python -m pytest -q tests/test_guides.py -k several_calls
```

One web test, and the formatting check that `lint` does not cover, from the root:

```powershell
npm run test --prefix apps/web -- tests/unit/search.test.ts -t "link"
```

```powershell
npm run format:check --prefix apps/web
```

Story CLIs, from `services/intelligence`: `python -m src.chronicle scout|check|build|load <world>
[arc]` for the file library; `src.build_story_pack`, `src.import_story_pack` and
`src.research_worker --once` for the database paths. Database setup is in
`docs/atlas-and-research.md`; Compose needs `SEARXNG_SECRET` set even to start only Postgres.

### Test and build traps

- The default `pytest` run is not purely in-process: `tests/test_reader_propagation.py` starts a
  Next dev server and installed Chrome (about a minute), so it needs `apps/web/node_modules`.
- That test, `next dev` and `next build` rewrite `apps/web/next-env.d.ts`. Restore it before
  committing: `git checkout -- apps/web/next-env.d.ts`.
- Opt-in tests: `TEST_DATABASE_URL` (must end in `_test`) for PostgreSQL,
  `CHRONICLES_TEST_BROWSER=1` for the controlled-rendering test. `npm run test:e2e` needs seeded
  Postgres and the API on port 8000.
- Web unit tests run in a Node environment and only match `tests/unit/**/*.test.ts`. Keep testable
  logic in plain modules such as `features/*/model.ts`, not in components.

## Architecture

Backend layers are `domain` → `application` → `infrastructure` → `presentation`.
`tests/test_architecture.py` enforces the inner two: `application` may not import FastAPI,
SQLAlchemy, infrastructure or presentation, and `domain` also not Pydantic or `application`.

### Three product paths

1. **Search and guide pages (current).** `/` → `features/search` → Next route
   `app/api/atlas/guides` → `presentation/api/guides.py` →
   `infrastructure/guide_service.py`, the composition root. `application/guide_jobs.py` runs one
   job at a time and saves progress; `guide_builder.py` chains `guide_research` (choose and
   translate passages), `guide_writer` and `guide_check`; then `illustration` and
   `art_director`. Everything is JSON under `library/_guides/`. See
   `docs/search-and-guides.md`.
2. **Story builds and draft worlds.** `/new` → `presentation/api/builds.py` →
   `infrastructure/story_builds.py` and `story_pipeline.py` → the `story_*` and `scout` modules.
   Files live in `library/<world>/<arc>/`. Loading publishes only into a `<world>-draft`
   universe in Postgres, which `/atlas` shows (`features/article` is the journey page). See
   `docs/story-packs.md`.
3. **Legacy research and arc pipelines.** `research_worker.py`, `orchestration/` (LangGraph),
   `application/arc_*` and the benchmark scripts. Not to be extended or removed without approval.

The newer paths still import from legacy-looking modules (`research_contracts.StructuredModel`
and `InferenceFailure`, `knowledge_presentation.Infer`, `research.SourceRejected`,
`infrastructure/sources.py`), so audit callers before deleting anything.

### Model calls

`application/inference.py` routes between providers and applies the privacy rule;
`infrastructure/inference.py` builds the Groq → Gemini → Ollama chain. The current paths call it
through `story_pipeline.model_calls(...)`, which returns an `Infer(prompt, schema, task)`
function. Application code depends only on that signature, so tests pass a fake. When a source
may go to the cloud there is **no local fallback**: the call waits, then fails.

Replies are cached on disk, keyed by task, schema **name**, prompt and rules. Changing a prompt
or rules spends quota again. Changing a schema's fields under the same name reuses old replies,
which must still validate. Live builds use small daily free allowances, so use fake models in
tests and do not start live builds just to check code.

### Browser to API

The browser calls only Next route handlers under `app/api/atlas/`. They reach fixed backend
paths through the server-only proxies in `src/lib/`; server components use `src/lib/api.ts`.
Writes are checked twice: the route checks the request origin, and the builds proxy adds the
`X-Chronicles-Local: 1` header the API requires. A new guide endpoint therefore needs the FastAPI
route and an entry in the path allow-list (`guidePath` in `features/search/model.ts`).

A story's look is chosen server-side (`art_director.py`, with readable colours derived in
`story_theme.py`), sent with each job, and drawn by `features/theme/story-theme.ts` and
`app/designs.css`.
