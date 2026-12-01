# Chronicles

**A story atlas built on free cloud models.** Type what you want to know about a story. Chronicles
reads sources you approve, writes a summary, arc or character page, ties every paragraph to a
source, and dresses the page to suit that story.

It runs on your own computer, on a budget: free model allowances, one key per provider, no
accounts, no hosting and no deployment. Pages are **AI drafts for you to check**, never verified
canon.

![The search screen with saved pages, each card in its own story's look](docs/images/search-home.jpg)

> **About the screenshots.** They show the real screens filled with demonstration pages written by
> hand from the sample stories in [`samples/`](samples/), so that no third-party text or artwork is
> committed here. No model wrote them. The line "An AI draft from Wikipedia" is the app's fixed
> label for real pages. Real pages may also show pictures, which these demonstrations leave out.

**Contents:** [What it does](#what-it-does-today) · [How a page is made](#how-a-page-is-made) ·
[Sources and rules](#sources-and-rules) · [The original plan and how it shifted](#the-original-plan-and-how-it-shifted) ·
[What is planned](#what-is-planned) · [Our approach](#how-we-approach-it) · [Run it](#run-it)

## What it does today

| You ask for | You get |
|---|---|
| A story's summary | Premise, the story so far, main cast and supporting cast |
| One arc | How it begins, what happens, how it ends, and what the anime added, when a page lists it |
| One character | Overview, background, personality, powers, role arc by arc, episode moments, relationships, latest status |
| A whole story | Not built. It is too much for one page, so you are offered the three choices above |

A section the sources say nothing about is reported as not found. It is never filled in.

### Say what you want, then approve it

A model reads your search and says what it understood. You can correct it, look for more pages
and add your own. No page is read until you tick the approval box.

![The approval step showing how a search was read, with the consent checkbox](docs/images/search-approval.jpg)

### Read the page

![A character page with numbered sources and a contents rail](docs/images/character-page.jpg)

### Check any paragraph

Each number opens the passage the paragraph came from. A translated passage keeps the original
beside the English.

![A source opened under a paragraph](docs/images/source-check.jpg)

### Meet the cast

![Main and supporting cast cards](docs/images/summary-cast.jpg)

### Each story gets its own look

Colours, heading type, opening layout, shapes, background and artwork are chosen per story from a
fixed set of designs, and colours are adjusted until text stays readable. Compare this arc page
with the ones above.

![A second story with a light, centred design](docs/images/second-story.jpg)

### Also in the app

- **Build an arc from a fan wiki** (`/new`): for wikis whose terms allow it, with a page list you
  review, producing a draft journey map of the arc ([story packs](docs/story-packs.md)).
- **Story atlas** (`/atlas`): the earlier illustrated atlas and graph, which also shows draft
  journeys ([atlas and research notes](docs/atlas-and-research.md)). It needs the database.

## How a page is made

```mermaid
flowchart TD
    Q["You type a search"] --> I{"What is being asked?"}
    I -->|a whole story| N["Not built: pick a summary, arc or character"]
    I -->|summary, arc or character| A["You check it, add pages if you like, and approve"]
    A --> R["Read Wikipedia in English, Japanese and Chinese, plus your pages"]
    R --> C["Choose the passages that matter"]
    C --> T["Translate to English, keeping the originals"]
    T --> W["Sort into sections and write each one"]
    W --> K["Check every sentence against the passages"]
    K --> P["Find pictures"]
    P --> D["Choose the story's look"]
    D --> G["A page with numbered sources"]
```

The "agents" are plain steps in one pipeline, not an agent framework. Models make narrow choices;
code decides what is allowed and what gets kept.

| Step | What it does | Code |
|---|---|---|
| Search reader | Says whether you asked for a summary, arc, character or whole story | `search_intent.py` |
| Researcher | Searches for more pages and screens them by site rules; you pick | `researcher.py` |
| Gatherer | Chooses related pages and passages within a size limit, then translates them | `guide_research.py` |
| Writer | Writes each section from its own passages, and the cast | `guide_writer.py` |
| Checker | Judges each sentence; keeps a doubted one only if code finds real quoted words for it | `guide_check.py` |
| Illustrator | Matches covers and portraits to names; uncertain matches stay as initials | `illustration.py` |
| Art director | Picks the story's design from fixed choices | `art_director.py` |

All are in `services/intelligence/src/application/`. The full design, the checker's measured
accuracy and the current limits are in [search and guide pages](docs/search-and-guides.md).

### Models

| Order | Model used here | Free limits seen on 2026-11-29 |
|---|---|---|
| 1 | Groq `openai/gpt-oss-120b` | 8,000 tokens a minute, 200,000 a day |
| 2 | Google `gemini-3.5-flash-lite` | 15 requests a minute, 500 a day |
| Local | Ollama `qwen3.5:4b` | Runs on your PC; the fan-wiki builder and research engine use it for text that may not leave it |

Providers can change these limits. When one is reached the next provider takes over. **Search
pages do not fall back to the local model:** if both clouds are used up, the build waits or stops,
and **Try again** later reuses every reply already saved. Keys are never rotated to get past a
limit.

## Sources and rules

| Used | For |
|---|---|
| Wikipedia in English, Japanese and Chinese (CC BY-SA) | The text of search pages, read as ordinary article pages |
| Up to six pages you add or tick | Extra detail, only if robots rules allow it and you confirm the terms |
| Groq's built-in web search | Finding candidate pages; only the story and subject names are sent |
| AniList and Wikimedia | Pictures, shown from their own hosts with credit |
| MediaWiki wikis you approve | The fan-wiki builder |

| Not used | Why |
|---|---|
| Fandom | Its terms forbid automated reading |
| Reddit | Its robots rules refuse automated reading, and its API needs approval |
| MyAnimeList; Game Rant, Screen Rant, CBR and other Valnet sites | Their terms forbid scraping |
| Stack Exchange | Refuses crawlers, and its API terms have not been checked |

- No page is read without your approval. A bot check is never worked around.
- Playwright (a headless browser) only renders an allowed page that arrived empty. It does not
  search, fill forms or get past errors.
- Source text, saved pages and picture addresses stay in git-ignored folders. Pictures are not
  copied or sent to a model. Most such art is copyrighted: this is for private local use.
- The free tier of Gemini may use submitted text to improve Google's products. The approval box
  says so.

## The original plan and how it shifted

### The original plan (2026-11-12)

The project began as **Universe Atlas**: a local, read-only map of a fictional world as a graph of
characters, places and events. The first phase deliberately had no AI, research automation,
accounts, cloud storage or deployment; research agents were left for a later phase. The content
was a small, hand-written sample of Re:Zero's opening.

![The first version: a catalogue of worlds with one hand-written atlas](docs/atlas-preview.jpg)

### How it changed

| When | Direction | What we learned, and why it moved on |
|---|---|---|
| 11-12 | **Read-only graph.** Curated data in PostgreSQL, explored as a map | A graph alone did not read like a story |
| 11-12 | **Illustrated atlas.** One canvas, then a horizontal chronicle with lore branches | It looked like a journey, but every moment had to be written by hand |
| 11-12 to 11-15 | **Research engine.** LangGraph agents, quoted evidence, verification, publication into the graph, retrieval and encyclopedia pages | Strict publication worked but produced little: one benchmark added seven nodes and eight edges, and some write-ups were withheld |
| 11-16 to 11-25 | **Verified arc articles.** Planning, grounding and review passes to compose One Piece arcs | The strict gates kept rejecting prose; the target arc article was never published, and calls and keys ran short |
| 11-25 to 11-27 | **Reviewed drafts.** Read a whole arc, draft it, let a person correct it | Readable drafts arrived. The project was then paused over budget |
| 11-27 | **Restart on free models.** One key per provider, any story, a file library, an agent that finds wiki pages, a themed journey page, a new-story screen | The richest fan wikis forbid automated reading, so depth depends on what may be read |
| 11-27 | **Search first.** Ask for a summary, an arc or a character; whole stories are refused | Matches how a reader actually asks. This is the current product |
| 11-29 | **Detail and look.** Pictures, per-story design, extra pages, a researcher, a repaired checker | The first checker removed many true sentences; judging one sentence at a time fixed most of it |

![The illustrated chronicle of 11-12, with hand-written moments](docs/phase-2-5b-overview.jpg)

What changed in substance:

| Then | Now |
|---|---|
| Hand-written sample data | Pages built from sources on request |
| No AI | Free cloud models, and a local model for text that stays on the PC |
| One story, shaped around it | Any story, with no story-specific code |
| A map you browse | A question you ask, then a page you read |
| Verified canon in a database | Cited drafts in local files that you check yourself |
| One look | A look for each story |

The earlier engine is still in the code and is not being extended. It will be removed only after
the new path is proven and a check of what still uses it is approved. Its reports are in
[`docs/`](docs/), starting from the [verification history](docs/verification.md).

## Where it stands

Tried live on Re:Zero (summary and cast, arc 3, two characters), one My Hero Academia character
and one One Piece arc, giving pages of roughly 1,000 to 2,800 words. The quickest page took about
two minutes; when the daily free allowances run out, a page waits until they reset.

**Known limits**

- Wikipedia is much thinner than a fan wiki, so later arcs and minor characters get little.
- Machine translation can mistake who did what.
- The checker can miss errors and remove true statements. On a hand-labelled sample from one page
  (44 true and 22 false judgements, one model) it removed 4 true ones and caught 17 false ones.
  The earlier version removed 25 and caught 19. The sample is small.
- Writers sometimes add details their sources do not state, and the checker has let some through.
- Anime-original material is marked only when a page lists it as a whole story with its episodes.
- No chapter-by-chapter spoiler limit on search pages, only a warning before the page opens.
- Pictures from AniList cover anime and manga only.
- A recent change that lets Groq answer the writer has not yet completed a full page, and the cast
  request is still too large for Groq alone.

## What is planned

Nothing in this section is built. The order may change.

**Next**

- Prove the Groq change on a full page.
- Make the cast request small enough for Groq, and use fewer calls per page.
- Improve the checker and measure it on a larger sample.

**After that**

- More sources, each only after its terms are checked.
- Pictures for stories AniList does not list.
- A chapter or episode spoiler limit on search pages.
- "What do we learn later?" lookups for a character or item.
- Screens built around one arc: arc hub, character dossier, connections and gallery.
- Game lore scattered across books and items, with Genshin Impact and Honkai: Star Rail as the
  targets.

**Housekeeping**

- Decide whether the fan-wiki builder and journey page stay beside search pages.
- Remove the legacy research and arc pipelines, after a caller check and approval.
- Give Wikimedia a contact address in the reader's identification, as it asks.

## How we approach it

1. **Budget first.** Free allowances, a slow PC in mind, saved replies so nothing is paid for twice.
2. **Permission first.** Check a site's rules and terms, ask before fetching, keep links and licences.
3. **Cite everything.** A paragraph with no source is dropped. Drafts are labelled as drafts.
4. **Models propose, code decides.** Choices come from fixed lists, replies follow a schema, and
   code checks numbers, names, quotes, colours and addresses.
5. **Any story.** No story-specific code, layouts or colours.
6. **Say what is missing** instead of filling the gap.
7. **Small steps.** Plan, build, test with stories the project owns, read the real output, commit.
8. **Report quality from reading the pages,** not from test counts.

The working rules for contributors and coding agents are in [AGENTS.md](AGENTS.md).

## Run it

Written for Windows and PowerShell. You need Python 3.11+, Node.js 20.9+ and npm. Google Chrome
is used for pages that arrive empty and for browser tests. Docker is needed only for the story
atlas.

### Install

From the repository root, one block at a time:

```powershell
python -m venv .venv
```

```powershell
.\.venv\Scripts\python -m pip install -r services/intelligence/requirements-dev.lock
```

```powershell
.\.venv\Scripts\python -m pip install --no-deps -e services/intelligence
```

```powershell
npm ci --prefix apps/web
```

Create the two settings files. Existing ones are left alone:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

```powershell
if (-not (Test-Path apps/web/.env.local)) { Copy-Item apps/web/.env.example apps/web/.env.local }
```

### Add your keys

In the root `.env` (git-ignored; never commit it):

| Setting | Value |
|---|---|
| `GROQ_API_KEY_1` | Your Groq key; also used by the web search for extra pages |
| `GROQ_MODEL` | `openai/gpt-oss-120b` |
| `GEMINI_API_KEY_1` | Your Google AI Studio key |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` |
| `AI_CLOUD_CONTENT_ALLOWED` | `true`, or search pages cannot use the cloud models |

### Start

Terminal 1, from the repository root:

```powershell
.\.venv\Scripts\python -m uvicorn src.main:app --app-dir services/intelligence --host 127.0.0.1 --port 8000
```

Terminal 2, from the repository root:

```powershell
npm run dev --prefix apps/web
```

Open <http://127.0.0.1:3000>. API documentation is at <http://127.0.0.1:8000/docs>. The API is
meant for this computer only; do not expose it. For the story atlas, see
[database setup](docs/atlas-and-research.md#database-migration-and-illustrative-sample).

### Checks

From `services/intelligence`:

```powershell
..\..\.venv\Scripts\python -m ruff check .
```

```powershell
..\..\.venv\Scripts\python -m ruff format --check .
```

```powershell
..\..\.venv\Scripts\python -m mypy -p src
```

```powershell
..\..\.venv\Scripts\python -m pytest -q
```

From the repository root:

```powershell
npm run lint --prefix apps/web
```

```powershell
npm run typecheck --prefix apps/web
```

```powershell
npm run test --prefix apps/web
```

```powershell
npm run build --prefix apps/web
```

Default tests need no database or keys. One backend test also starts the web app and Google
Chrome and takes about a minute, so install the web packages first. It rewrites
`apps/web/next-env.d.ts`, as building does; do not commit that change. The opt-in database and
browser tests are described in the [atlas and research notes](docs/atlas-and-research.md).

## Repository map

| Path | Contents |
|---|---|
| `services/intelligence/src` | Python backend: `domain`, `application`, `infrastructure`, `presentation` |
| `apps/web` | Next.js app: search, guide pages, new-story screen, atlas |
| `samples/` | Small stories written for this project |
| `library/` | Your saved pages and sources (git-ignored) |
| `docs/` | Design notes, contracts and historical reports |

More: [search and guide pages](docs/search-and-guides.md) · [story packs](docs/story-packs.md) ·
[atlas and research notes](docs/atlas-and-research.md) ·
[architecture](docs/architecture/overview.md) · [verification history](docs/verification.md)
