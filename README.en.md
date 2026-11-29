<p align="center">
  <img src="docs/assets/productflow-brand-concept.png" alt="ProductFlow product-workflow brand artwork" width="168">
</p>

# ProductFlow

[中文](README.md) | [English](README.en.md)

<p align="center">
  <a href="https://draw.devbin.de"><strong>Live Demo</strong></a>
</p>

ProductFlow is an open-source workspace for product visual production. A user uploads real product references, chooses the required image types and quantities, and works with a workflow Agent to clarify price, style, text language, copy requirements, and other missing information. The confirmed result becomes an editable, executable image-production workflow.

The business backend of this repository is **mid-migration**: it moves from Go to Python / FastAPI. The migration contract lives in [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md).

> ### Migration Status
>
> The migration runs in seven stages, P0 through P6. P0 (repository merge and skeleton) has landed: the Python base, the frontend, the Agent service, the contract snapshot and the archive directory are in place, and `justfile`, `docker-compose*.yml`, the AGENTS system and the release scripts have been rewritten in their Python form. The P1–P5 capability alignment has not started.
>
> **Available today**
>
> | Directory | Content | Status |
> |---|---|---|
> | `backend/` | Python 3.12 + FastAPI + SQLAlchemy 2.0 + Alembic + Dramatiq/Redis, source under `backend/src/productflow_backend/`, currently serving 62 HTTP endpoints, 29 Alembic migrations and 22 pytest modules | Available |
> | `web/` | React 19 + Vite 7 + TypeScript + TanStack Query + React Flow + Tailwind v4, adopted unchanged from the Go branch (73,974 lines) | Frontend implementation is complete; integration with the backend waits for routes such as `/api/v2` |
> | `agent-service/` | Node 22 + Pi SDK conversational Agent runtime, adopted unchanged from the Go branch | Available; its `/api/internal/v1/*` contract against the Python backend belongs to P4 |
> | `contracts/` | Sealed snapshot of 241 HTTP routes | Contract baseline for the migration |
> | `legacy/vue-node/` | The original Vue 3 + Express multi-vendor image workspace of this repository | Archived; keeps Git history and the adapter-layer porting source |
>
> **Still to be delivered**
>
> - The Python backend currently serves 62 endpoints under `/api/auth`, `/api/products`, `/api/settings`, `/api/image-sessions`, `/api/gallery`, `/api/generation-queue` and similar prefixes, and 27 of them match the contract snapshot route by route. The frontend depends on `/api/v2` (68 routes), `/api/v3` (38), `/api/media-library` (21), `/api/ops` (13), `/api/account` (7) and `/api/internal` (56); P1–P5 add them.
> - **The full workbench is unavailable until the migration completes.** Actions on those pages return 404.
> - P1 = nine-vendor adapter layer + `/v1` open API + multi-tenant membership model; P2 = schema-v3 graph engine; P3 = media layers / recipes / delivery / local edit; P4 = image sessions and Agent integration; P5 = quota / operator console / evaluations / release.
> - The toolchain has completed its Python rewrite: `justfile` provides `just migrate` / `just api` / `just worker` / `just api-test` / `just gate`, and the services in `docker-compose.yml` are `productflow-backend` / `productflow-worker` / `productflow-migrate` / `productflow-agent-service` / `productflow-web`.
> - A standalone dispatcher process does not exist yet. Business recovery runs in the API startup hook and the worker entry point.
>
> This document describes verified current behavior only. Directions that are not implemented are labeled as such.

## Current Capabilities

The list below describes the full workbench behavior implemented by the frontend (`web/`). Each entry states whether the Python backend serves the matching endpoints today; entries marked "to be delivered" are unavailable until the migration completes.

### Agent Product Creation

- `/products/new` is the canonical creation route. A product name is enough to open the Agent conversation; send reference photos and image requirements there.
- The create form accepts image types and one to six PNG, JPEG, or WebP references for direct canvas create.
- The Agent can ask for price, generation style, image text language, copy requirements, and visual-system decisions.
- Starting a conversation persists a live schema-v3 graph and opens the product workbench. The Agent edits that graph with ChangeSets; multi-node changes are confirmed on the canvas.

Backend endpoints: `/api/v2/agent-product-workspaces`, `/api/v2/products`, `/api/v2/products/{product_id}/agent-conversations`, `/api/internal/v1/*`. **To be delivered (P1–P4)**.

### Workflow Canvas

- The current node types are `product_source`, `image_asset`, `creative_brief`, `visual_system`, `image_prompt`, and `image_generation`.
- The canvas supports adding nodes, drawing edges, moving, deleting, multi-selecting, zooming, panning, automatic layout, and keyboard shortcuts.
- Folders organize local workflow sections and reduce visual complexity in larger DAGs.
- The inspector edits prompts, reference bindings, visual-system overrides, aspect ratio, resolution, quality, text policy, and delivery specifications.
- Generated images are held by their image nodes and also enter the product's canonical image library.
- Workflow reuse comes from user-saved `WorkflowRecipe` records or `recipe_fragment` records.

Backend endpoints: `/api/v3/products/{product_id}/workflows/*`. **To be delivered (P2)**. The Python backend currently exposes an earlier set of workflow endpoints (`/api/products/{product_id}/workflow*`); that endpoint family is absent from the 241-route contract snapshot.

### Image Library and Iterative Generation

- `/media-library` is the cross-product canonical media library with search, folders, tags, archive/restore, and batch organization. Workflow sub-libraries associate the same assets without copying media bytes.
- The product image library provides an Explorer-style directory tree, folders, filters, sorting, rename, move, preview, multi-selection, and downloads.
- Each image node binds one current image; the library retains every upload, workflow result, and image-session attachment for the product.
- Product cover selection is automatic, with current cover APIs available for an explicit change.
- `/image-chat` supports reference images, branch bases, multiple candidates, cancel, retry, download, and save-to-product.

Backend endpoints: `/api/media-library` (**to be delivered, P3**), `/api/v2/product-image-assets` (**to be delivered, P3**), `/api/image-sessions` (**available**, 12 endpoints).

### Providers and Runtime

- `/settings` manages provider profiles and the three purposes: `prompt`, `agent`, and `image`.
- A profile stores Base URL, API key, capabilities, and default models. List responses expose only a `has_api_key` boolean.
- Image bindings support OpenAI Responses, OpenAI Images-compatible APIs, and Google Gemini image capabilities.
- Advanced image fields include quality, format, compression, background, moderation, action, input fidelity, and partial images. Business selections own generation count.
- Agent Turns run in a separate Node.js 22 service backed by the Pi SDK ProductFlow adapter. SSE supports reconnect and replay; Pi operating-system tools are disabled.
- Dramatiq workers and Redis execute image and delivery jobs. PostgreSQL stores business state, and storage holds media bytes.

Backend endpoints: `/api/settings` (**available**, 13 endpoints), `/api/internal/v1/*` (**to be delivered, P4**).

## Current Scope

- The Python backend is currently a single-administrator model: login uses `ADMIN_ACCESS_KEY`, and the login state lives in a signed cookie named `session`. Merchant-scoped member accounts, email-code registration and password recovery belong to P1.
- No multi-organization workspace switching, team UI, real payments, automatic publishing, ad delivery, or video generation. Quota is metered in internal units only, without real payment integration (P5).
- Authentication rate limiting, cross-merchant 404 isolation and operation auditing belong to P1–P5.
- Public demo data and local development databases may be recreated during breaking updates.
- Empty and existing databases run Alembic migrations (`alembic upgrade head`). The main repository does not backfill or keep compatibility layers for old data.

## Routes

| Route | Purpose | Backend status |
|---|---|---|
| `/login` | Administrator-key login | Available (`/api/auth/session`) |
| `/account` | Personal profile, password and active sessions | To be delivered (P1, `/api/account`) |
| `/ops` | Administrator merchant and product management, task records and quota history | To be delivered (P5, `/api/ops`) |
| `/password-recovery` | Email-code password recovery | To be delivered (P1) |
| `/home` | Feature navigation and real product showcase | To be delivered (depends on `/api/v2/products`) |
| `/products` | Product list | To be delivered (P2–P3, `/api/v2/products`) |
| `/products/new` | Agent product creation | To be delivered (P1–P2) |
| `/products/:productId` | Agent conversation, schema-v3 workflow, and image library | To be delivered (P2–P3) |
| `/image-chat` | Iterative text/image generation | Partially available (`/api/image-sessions` is served) |
| `/media-library` | Global media library | To be delivered (P3) |
| `/settings` | Providers and runtime settings | Available (`/api/settings`) |
| `/help` | In-product help | Static page, available |

Repository documentation:

- [Documentation map](docs/README.md)
- [Product requirements](docs/PRD.en.md)
- [User guide](docs/USER_GUIDE.en.md)
- [Architecture](docs/ARCHITECTURE.en.md)
- [Roadmap](docs/ROADMAP.en.md)
- [Python migration plan](docs/PYTHON_MIGRATION_PLAN.md)
- [Changelog](CHANGELOG.md)

## Technology

- Backend: Python 3.12, FastAPI, SQLAlchemy 2.0, Alembic, Pydantic v2 / pydantic-settings, Dramatiq + Redis, httpx, psycopg 3, Pillow.
- Agent service: Node.js 22.19+, Pi SDK (`@earendil-works/pi-coding-agent`), TypeScript 5.9, JSONL session files, and JSON event files.
- Frontend: React 19, Vite 7, TypeScript 5.9, React Router, TanStack Query v5, React Flow (XYFlow) 12, and Tailwind CSS 4.
- Model SDKs: OpenAI-compatible adapters and Google GenAI on the Python side; Pi SDK on the Agent side.
- Storage and middleware: PostgreSQL 16, Redis 7, local filesystem storage.
- Toolchain: uv / pip, pnpm 10, Docker Compose, just.

## Repository Layout

```text
ProductFlow/
  backend/
    src/productflow_backend/
      domain/           # Pure business rules: enums, errors, workflow rules
      application/      # Use-case orchestration
      infrastructure/   # DB, image/text providers, storage, queue
      presentation/     # FastAPI routes, Pydantic DTOs, auth dependencies
    tests/              # pytest suite
    alembic/versions/   # 29 migrations
    alembic.ini
    pyproject.toml
    uv.lock
    Dockerfile
  web/
    src/
    public/
    e2e/
  agent-service/
    src/
    .pi/skills/
    evals/
  contracts/            # Sealed snapshot of 241 routes
  docs/
    audits/tasks/       # Internal task board
  evals/
  ops/
  release/
  scripts/
  legacy/vue-node/      # Archived Vue 3 + Express workspace (porting source and reference)
  AGENTS.md
  python/AGENTS.md
  web/AGENTS.md
  CONTEXT.md
  docker-compose.yml
  justfile
```

## Docker Compose

`docker-compose.yml` is in its Python form. Services and responsibilities:

| Service | Technology | Port | Responsibility |
|---|---|---|---|
| `productflow-web` | React build output + nginx | 29281 | Browser SPA, reverse-proxies `/api/` to the backend |
| `productflow-backend` | FastAPI (uvicorn) | 29280 | Business HTTP; `/healthz` health check |
| `productflow-worker` | Dramatiq (2 processes × 4 threads) | — | Image generation, graph runs, delivery, local edit, Agent sync; runs business recovery at startup |
| `productflow-migrate` | Alembic | — | Standalone migration step `alembic upgrade head`, completed before the API starts |
| `productflow-agent-service` | Node 22 + Pi SDK | 29284 | Conversational Agent, in the default profile `agent`, enabled explicitly |
| `productflow-postgres` | PostgreSQL 16 | 15432 | Authoritative business state |
| `productflow-redis` | Redis 7 | 16379 | Queue broker |

There is no standalone dispatcher service: business recovery runs in the API startup hook and the worker entry point.

### 1. Prepare Configuration

```bash
cp .env.example .env
```

Replace at least `ADMIN_ACCESS_KEY`, `SESSION_SECRET`, `SETTINGS_ACCESS_TOKEN` and `POSTGRES_PASSWORD`, and give `SETTINGS_ACCESS_TOKEN` a value that differs from `ADMIN_ACCESS_KEY`.

### 2. Start the Full Stack

```bash
docker compose up -d --build
```

The Agent service declares `profiles: ["agent"]` and does not start by default; enable it explicitly:

```bash
docker compose --profile agent up -d --build
```

Production-style ports (PostgreSQL and Redis stay unpublished on the host; only the Web and backend ports remain for a reverse proxy):

```bash
docker compose -f docker-compose.yml -f docker-compose.prod-ports.yml up -d --build
```

Default endpoints:

- Web: `http://127.0.0.1:29281`
- Backend health: `http://127.0.0.1:29280/healthz`
- Web proxy health: `http://127.0.0.1:29281/api/healthz`

### 3. Data and Logs

```bash
docker compose logs -f productflow-backend productflow-worker productflow-web
docker compose down
```

`docker compose down` keeps volumes. To intentionally clear demo PostgreSQL, Redis, media storage, and the Agent journal:

```bash
docker compose down -v
```

Set `STORAGE_HOST_PATH=/absolute/host/path` to use a host directory. When omitted, Compose uses the `productflow-storage` named volume.

## Local Development

### 1. Prerequisites

- Python 3.12+
- Node.js 22.19+ and pnpm 10
- Docker / Docker Compose
- `just` (recommended)
- `uv` (optional; `backend/uv.lock` pins the dependency versions)

### 2. Development Configuration

```bash
cp .env.example .env
cp .env.dev.example .env.dev
cp web/.env.example web/.env
```

Keep the PostgreSQL password consistent between `.env` and `.env.dev`. Use separate random values for the bootstrap key, session secret, and internal Agent service token.

### 3. Install Backend Dependencies

```bash
cd backend
uv sync --extra dev
source .venv/bin/activate          # Windows: .venv\Scripts\activate
```

The `dev` extra provides pytest and ruff; use `uv sync` for the runtime dependencies alone. Versions are locked in `backend/pyproject.toml` and `backend/uv.lock`.

Without `uv`, use a standard venv:

```bash
cd backend
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

The `just` recipes call `python3` / `python` from `PATH` through `scripts/with_dev_env.sh`, so activate the virtual environment first; `just api` / `just worker` / `just migrate` then run on the interpreter that holds the project dependencies.

### 4. Start Dependency Services and Run Migrations

```bash
docker compose up -d productflow-postgres productflow-redis
just migrate
```

`just migrate` is equivalent to `cd backend && alembic upgrade head`, and needs `DATABASE_URL` pointing at a ready PostgreSQL instance. There are 29 migration versions; Alembic is the schema authority, and SQLAlchemy `create_all` is not used on the production path.

### 5. Start the Local Development Environment

```bash
just dev
```

`just dev` stops leftover processes, starts PostgreSQL and Redis, applies the migrations, and then brings up the API, worker, Agent service, and Web in parallel. Run them separately when you need separate logs:

```bash
just api
just worker
just agent-service-run
just web-dev
```

Those recipes load `.env.dev` through `scripts/with_dev_env.sh`. `just web-dev` proxies `/api/` to `http://127.0.0.1:${APP_PORT:-29282}`.

Install both dependency trees before the first run:

```bash
just web-install
just agent-service-install
```

Default development endpoints:

- API: `http://127.0.0.1:29282`
- Agent service: `http://127.0.0.1:29284`
- Web: `http://127.0.0.1:29283`
- Backend health check: `http://127.0.0.1:29282/healthz`

Without `just`, the Python-side commands are:

```bash
cd backend && uv run --extra dev alembic upgrade head
cd backend && uv run --extra dev uvicorn productflow_backend.main:app --host 127.0.0.1 --port 29282 --reload
cd backend && uv run --extra dev dramatiq productflow_backend.workers
```

### 6. justfile Commands

| Command | Purpose |
|---|---|
| `just migrate` | Apply the Alembic schema |
| `just api` | Start FastAPI (`${APP_PORT:-29282}`) |
| `just worker` | Start the Dramatiq worker (2 processes × 4 threads) |
| `just api-test` | Full backend gate |
| `just api-test-file <path>` | Focused single-file regression |
| `just api-test-live-providers` | Live provider gate (opt-in) |
| `just web-install` / `web-dev` / `web-build` / `web-test` / `web-lint` / `web-preview-prod` | Frontend dependency install, dev server, build with bundle budgets, tests, lint, preview |
| `just agent-service-install` / `-run` / `-test` / `-check-contracts` / `-generate-contracts` | Agent service dependencies, run, tests, and contract artifacts |
| `just agent-evals-*` | Agent evaluation layers, mostly requiring a real model and opt-in |
| `just dev` / `just dev-stop` | One-command development stack and leftover-process cleanup |
| `just staging-up` / `just staging-down` | Multi-replica staging stack |
| `just docs-check` | Documentation contract check |
| `just gate` | Full local gate: `docs-check` + `api-test` + `web-test` + `web-lint` + `web-build` |
| `just release-*` | Release scripts |
| `just wipe-dev-data` / `just seed-dev-providers` | Development data cleanup and provider seeding |

There is no standalone dispatcher recipe: business recovery runs in the API startup hook and the worker entry point.

## Verification

The full local gate is one command:

```bash
just gate
```

`just gate` runs `just docs-check`, `just api-test`, `just web-test`, `just web-lint`, and `just web-build` in sequence. Run a single step on its own:

```bash
just docs-check
just api-test
just web-test
just web-lint
just web-build
just agent-service-test
```

Backend tests that need PostgreSQL are skipped when `DATABASE_URL` is unset; the current `backend/tests/conftest.py` uses a per-test SQLite file and a temporary local storage directory. Gates against real providers are explicit opt-in:

```bash
just api-test-live-providers
```

The browser-level real-image gate needs a running full stack and real provider bindings on the settings page. The backend endpoints it exercises are still missing, so it cannot run today.

## Release Script

```bash
just release-dry-run
just release
just release-build-images
just release-pack
just release-backup
just release-restore
just release-upgrade
```

`release-build-images` builds three images: `backend/Dockerfile` (Python backend and worker), `agent-service/Dockerfile` (Node Agent), and `web/Dockerfile` (React build output plus nginx). The release contract and the backup/restore runbook live in [release/README.md](release/README.md).

## Main API Resources

Endpoints currently served by the Python backend, grouped by prefix:

| Prefix | Count | Purpose |
|---|---|---|
| `/api/products` | 16 | Product CRUD, reference uploads, workflow DAG reads and writes, run and cancel |
| `/api/settings` | 13 | Runtime configuration, provider profiles and purpose bindings, import and export |
| `/api/image-sessions` | 12 | Iterative image sessions, generation tasks, cancel and retry, attach to product |
| `/api/workflow-nodes` | 5 | Node edits, copy, image and image-source bindings |
| `/api/auth` | 3 | Session create, read and delete |
| `/api/workflow` | 3 | Canvas templates and user template groups |
| `/api/gallery` | 2 | Generated image gallery |
| `/api/copy-sets` | 2 | Copy confirmation |
| `/api/source-assets` | 2 | Source asset download and delete |
| `/api/generation-queue` | 1 | Generation queue overview |
| `/api/image-session-assets` | 1 | Session asset download |
| `/api/workflow-edges` | 1 | Edge delete |
| `/api/posters` | 1 | Poster download |
| Total | 62 | Plus the `GET /healthz` health check |

The contract snapshot `contracts/http-routes.json` records 241 routes (`/api/v2` 68, `/api/internal` 56, `/api/v3` 38, `/api/media-library` 21, `/api/ops` 13, `/api/image-sessions` 12, `/api/settings` 11, `/api/auth` 8, `/api/account` 7, root 4, and others) and is the alignment target for the migration. The P6 drift regression requires the Python route registry to cover that snapshot.

The 27 endpoints that match the snapshot route by route are `/api/auth` 3, `/api/settings` 11, `/api/image-sessions` 11, `/api/image-session-assets` 1 and `/api/generation-queue` 1. The remaining 35 endpoints belong to the v0.1.0-era interface families (`/api/products`, `/api/gallery`, `/api/workflow`, `/api/workflow-nodes`, `/api/workflow-edges`, `/api/copy-sets`, `/api/source-assets`, `/api/posters`, plus three session and settings endpoints), and those paths are absent from the 241-route snapshot.

## Open Source and Security

- License: MIT; see [LICENSE](LICENSE).
- Contribution guide: [CONTRIBUTING.md](CONTRIBUTING.md).
- Security reporting: [SECURITY.md](SECURITY.md).
- Upstream acknowledgment: the business backend and frontend of this repository originate from the open-source project [yuqie6/ProductFlow](https://github.com/yuqie6/ProductFlow) (MIT License), Copyright (c) 2026 ProductFlow contributors. The upstream license and attribution continue to apply here.
- Do not commit `.env`, `web/.env`, storage, build output, caches, logs, or database dumps.
- Keep provider API keys in private configuration only.

ProductFlow uses OpenAI Codex during development. Thanks to the [LinuxDo](https://linux.do) community.
