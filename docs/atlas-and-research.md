# Story atlas and research engine

Setup and reference for the earlier parts of Chronicles: the graph atlas at `/atlas`, its
database, and the research engine. They still run, and draft journeys from
[story packs](story-packs.md) appear in the atlas. The current direction is
[search and guide pages](search-and-guides.md), which needs none of this. The research and arc
pipelines are not being extended.

Install the project first, as described in the [README](../README.md#run-it).

## Database, migration, and illustrative sample

Docker Desktop must be running with Linux containers, and port 5432 free. Compose reads
`SEARXNG_SECRET` from the root `.env` even when only the database is started, so give it any long
random value there. (`tools/start-search.ps1` generates one and starts the database and local
search together.)

```powershell
docker compose up -d --wait postgres
```

```powershell
Set-Location services/intelligence
```

```powershell
..\..\.venv\Scripts\python -m alembic upgrade head
```

```powershell
..\..\.venv\Scripts\python -m src.infrastructure.persistence.seed
```

Run the seed again safely. It inserts missing deterministic IDs, preserves existing rows and user
edits, and uses one transaction. Run one seed process at a time. A conflicting pre-existing
`re-zero` slug aborts the operation.

The sample contains one universe, one anime continuity, 15 nodes and 25 edges. It is hand-curated
**illustrative data**, limited to the original TV anime's opening episodes, with early-story
spoilers. It does not claim exhaustive or researched coverage. Reference:
[official first-season story guide](https://re-zero-anime.jp/tv/story/tv1r.html) (the guide
includes later episodes; the seed excludes them). No adaptation is assumed equivalent to another.

`compose.yaml` binds PostgreSQL to loopback and stores data in a named volume. The supplied
credentials are for local development. `docker compose stop` stops it without removing data. The
backend owns all schema changes; the frontend never connects to PostgreSQL.

## Settings

Backend settings read the process environment, the repository-root `.env`, and then `.env` in the
current directory (the process environment wins). `DATABASE_URL` must use
`postgresql+asyncpg://`. The frontend's `.env.local` sets `API_BASE_URL`; it is not a
`NEXT_PUBLIC_` variable. Restart services after changing settings. CORS origins are an explicit
JSON list for future direct browser clients; the frontend fetches server-side.

Start the API and web app as in the README, then open <http://127.0.0.1:3000/atlas>.

## The atlas

- The default view is a horizontal illustrated chronicle. Open a moment, expand a character, lore
  or place branch, and return to the saved story position. Free graph keeps the Sigma map.
  Desktop 1920×1080 is the primary target.
- The curated introduction covers four moments from the original anime's first episodes. Facts,
  interpretations and unresolved questions have distinct labels. Story order follows broadcast
  presentation, including repeated attempts; it is not inferred chronology.
- On the map, `/` searches, Tab and Enter reach entities, arrows pan, `+` and `-` zoom, and Home
  or the full-map control resets.

Notes: [continuous atlas](phase-2-atlas.md) ·
[narrative and lore](phase-2-5a-narrative.md) · [illustrated chronicle](phase-2-5b-pass-1.md) ·
[narrative contracts](contracts/narrative-api.md) · [backend integration](phase-3-increment-4.md)

## Research engine

The worker uses LangGraph with injected Ollama and cloud inference. Permitted URL and text
ingestion keeps evidence in PostgreSQL, retrieval combines lexical and pgvector search, optional
SearXNG provides discovery, and verified claims can be published into the graph through guarded,
reversible transactions. No seed content is presented as agent-discovered.

Apply migrations, start the API, then start the independent worker from `services/intelligence`:

```powershell
..\..\.venv\Scripts\python -m src.research_worker
```

Submit jobs through [local Swagger](http://127.0.0.1:8000/docs). The default
`AI_CLOUD_CONTENT_ALLOWED=false` keeps model context local, and Ollama must be running with the
configured chat model.

Notes: [architecture and worker runbook](phase-3-research.md) ·
[source registry and retrieval](phase-3-increment-3.md) ·
[relationship publication](phase-3-increment-5-4.md) ·
[verification history](verification.md)

## API contracts

| Route | Response |
| --- | --- |
| `GET /api/health` | `{status: "ok", database: "ready"}` after `SELECT 1` |
| `GET /api/universes` | Universe array, sorted by title |
| `GET /api/universes/{slug}` | Universe metadata |
| `GET /api/universes/{slug}/graph` | `{universe, continuities, nodes, edges}` |
| `GET /api/nodes/{id}` | `{node, edges}` with incoming and outgoing edges |
| `GET /api/universes/{slug}/arcs/{arc_id}` | Arc dossier and available article for a required `continuity_id`, with optional `spoiler_position` and `allowed_source_id` filters |

IDs are UUID strings; timestamps are ISO 8601. Graph edges expose `id`, `source`, `target`,
`relationship_type`, `description`, `universe_id` and a nullable `continuity_id`. Nodes have IDs
and typed attributes but no layout coordinates; the Sigma adapter owns layout. Errors use
`{code, message}` for missing records (404), invalid parameters (422) and unavailable persistence
(503). Empty catalogue and graph results are valid. The health endpoint checks connectivity, not
schema revision; use `alembic current` or `alembic check`.

## Database and browser tests

Default tests use in-memory SQLite with foreign keys, or fake repositories. They do not read
`DATABASE_URL` or need Docker. SQLite tests do not replace PostgreSQL migration verification.
One of them, `tests/test_reader_propagation.py`, starts the web app and installed Google Chrome
against an SQLite file.

For the opt-in PostgreSQL test, create a separate database **once**, from the root:

```powershell
docker compose exec -T postgres createdb -U atlas chronicles_test
```

```powershell
$env:TEST_DATABASE_URL = 'postgresql+asyncpg://atlas:atlas_local@127.0.0.1:5432/chronicles_test'
```

```powershell
Set-Location services/intelligence
```

```powershell
..\..\.venv\Scripts\python -m pytest -q
```

```powershell
..\..\.venv\Scripts\python -m alembic check
```

```powershell
Remove-Item Env:TEST_DATABASE_URL
```

The test rejects database names without `_test`, creates a uniquely named schema, runs the real
Alembic upgrade, seeds twice, reads through API dependencies, downgrades, and removes only that
schema. It never uses the normal database URL. `alembic check` reads `DATABASE_URL`.

The end-to-end tests need seeded PostgreSQL, the API on port 8000 and installed Google Chrome;
the runner starts or reuses the web app on port 3000:

```powershell
npm run test:e2e --prefix apps/web
```

## Architecture

See the [architecture overview](architecture/overview.md),
[backend ADR](adr/0001-backend-architecture.md), [persistence ADR](adr/0002-persistence.md) and
[repository guidance](../AGENTS.md).

- `services/intelligence/src/domain`: entities, graph invariants, enums, slug value object; no
  framework imports.
- `application`: repository Protocols, constructor-injected use cases, transport-independent DTOs.
- `infrastructure`: settings, SQLAlchemy models, async repositories and explicit mappings.
- `presentation`: API schemas, routes and FastAPI dependency composition.
- `apps/web`: Next.js App Router, strict TypeScript, Tailwind and the atlas rendering boundary.

## Troubleshooting

- **Docker pipe denied or connection failed:** start Docker Desktop, select Linux containers and
  run `docker info`.
- **Compose says `SEARXNG_SECRET` is missing:** set it in the root `.env`.
- **Port 5432 occupied:** stop the other service, or change the Compose host port and
  `DATABASE_URL` together.
- **Database does not exist or authentication failed:** check that `.env`, Compose settings and the
  existing volume's credentials agree. Changing settings does not reset an initialised volume.
  Keep the volume and fix the configuration.
- **Relation does not exist:** run `alembic upgrade head` from `services/intelligence`; no schema
  is created at startup.
- **Atlas unavailable:** check `/api/health`, migrations and `API_BASE_URL`. An unknown slug shows
  a separate not-found page. The error view has a retry action.
- **`ensurepip` or temporary-folder permission failure:** point `$env:TEMP` and `$env:TMP` at a
  writable folder. If the venv has no pip, run
  `python -m pip --python .\.venv\Scripts\python.exe install pip`, then install normally.
- **Package registry `ENOTFOUND`:** installing needs network and DNS access.
- **PowerShell activation policy:** call `.venv\Scripts\python` directly.
- **Async tests stall in a restrictive sandbox:** run them in a normal terminal.
