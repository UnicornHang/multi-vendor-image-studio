# Contributing to ProductFlow

[中文](CONTRIBUTING.md) | [English](CONTRIBUTING.en.md)

Thank you for considering contributing code, documentation, or issue reports to ProductFlow. ProductFlow is positioned as an open-source self-hosted project, with priority on local reproducibility, truthful documentation, and clear data/secret boundaries.

The business backend of this repository is **mid-migration**: it moves from Go to Python / FastAPI, and the migration contract lives in [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md). The paths, commands, and gates below describe the state during the migration.

## Before You Start

For initial orientation or setup, consult `README.en.md`. For day-to-day changes, follow [AGENTS.md](AGENTS.md) and read material relevant to the task. Reuse context already read while its relevant inputs remain unchanged:

- Backend changes follow the layering, dependency-direction and contract rules in [python/AGENTS.md](python/AGENTS.md), alongside the affected implementation and tests. Frontend changes use `web/AGENTS.md`.
- Domain or product-semantic changes use the relevant definitions in `CONTEXT.md` and `docs/PRD.en.md`; unclear code ownership calls for the relevant section of `docs/ARCHITECTURE.en.md`.
- Documentation edits use the ownership map in `docs/README.md`; unfinished directions belong in `docs/ROADMAP.en.md`. Read `docs/adr/` only for historical questions.
- The archived Vue 3 + Express workspace lives in `legacy/vue-node/`; it serves as reference and adapter-layer porting source, and does not continue on the mainline.
- Do not commit `.env`, `web/.env`, storage, caches, build outputs, logs, or local database dumps.

## Local Development

```bash
cp .env.example .env
cp .env.dev.example .env.dev
cp web/.env.example web/.env

cd backend && uv sync --extra dev      # without uv: python -m venv .venv && pip install -e ".[dev]"
source backend/.venv/bin/activate       # Windows: backend\.venv\Scripts\activate
```

The `just` recipes call `python3` / `python` from `PATH` through `scripts/with_dev_env.sh`, so activate the virtual environment first; the recipes then run on the interpreter that holds the project dependencies.

```bash
docker compose up -d productflow-postgres productflow-redis
just web-install
just agent-service-install
just dev
```

`just dev` stops leftover processes, starts PostgreSQL and Redis, applies the migrations, and then brings up the API, worker, Agent service, and Web in parallel. Run them separately when you need separate logs:

```bash
just migrate
just api
just worker
just agent-service-run
just web-dev
```

`just web-dev` proxies `/api/` to `http://127.0.0.1:${APP_PORT:-29282}`. The default `mock` provider does not require a real API key.

Without `just`, the Python-side commands are:

```bash
cd backend && uv run --extra dev alembic upgrade head
cd backend && uv run --extra dev uvicorn productflow_backend.main:app --host 127.0.0.1 --port 29282 --reload
cd backend && uv run --extra dev dramatiq productflow_backend.workers
```

## Code Ownership

The repository uses a **one writer per file or tightly coupled module** ownership model, described in the Multi-Agent Delivery section of [AGENTS.md](AGENTS.md). The rules:

- Parallel slices must not have intersecting file write scopes, and must not touch another slice's frozen inputs or runtime resources (shared provider settings, database, worker processes, evidence directories).
- Changes that pull in tightly coupled modules stay inside one delivery; slices are not split mechanically by file count or by frontend/backend boundary.
- A shared workspace has one designated Git writer, by default the primary agent. Sub-agents do not create claim commits, and do not push, reset, or revert.
- Ownership of a board task follows the task file and the board entry; the registration itself does not produce a commit.
- Before committing, use `git status --short` to confirm the actual changes and commit attribution.

## Board Protocol

The public in-repo task pool is at [docs/audits/tasks/](docs/audits/tasks/README.md), and the group charters and responsibility rulings are at [docs/audits/README.md](docs/audits/README.md).

- Task files are authoritative for status and delivery contracts; the board table is a synchronized index, and `just docs-check` verifies that both agree.
- Task lifecycle: `开放 -> 认领 -> 完成 -> archive` (open, claimed, done, archived). Claims, scope changes, blocks, and handoffs synchronize both places immediately and do not produce standalone status commits.
- A claim is a precondition for task-level analysis, including read-only investigation. Before claiming, read only the collaboration rules, the board, and candidate task packages, in order to run the conflict check.
- Completion requires the verification evidence named by the task contract. Missing credentials, non-executed runs, or invalid runs do not count as completion.
- When closing, move the task into `archive/`, update the board and the archive index, run `just docs-check`, and combine the results, tests, required living documentation, and the archive record into one delivery commit.
- Directly assigned fixes, design implementations, and read-only investigations need no ticket, but still respect registered write scopes and frozen resources.

## Common Checks

Choose checks from the [root verification matrix](AGENTS.md#testing-guidelines). Local logic changes need a regression near the trigger; shared contracts, persistence and cross-module changes need affected reader and writer coverage. Record required checks separately from optional broader validation.

The gates to run before committing:

| Gate | Command | Notes |
|---|---|---|
| Full local gate | `just gate` | Runs `docs-check`, `api-test`, `web-test`, `web-lint` and `web-build` in sequence |
| Documentation gate | `just docs-check` | Validates the documentation index, route table, board sync and in-repo links |
| Backend gate | `just api-test` | Full backend suite; use `just api-test-file <path>` for a focused file |
| Frontend gate | `just web-test`, `just web-lint`, `just web-build` | `web-build` includes bundle budgets |
| Agent gate | `just agent-service-test` | Agent service tests; `just agent-service-check-contracts` for contract artifacts |

`just api-test` skips the cases that need PostgreSQL when `DATABASE_URL` is unset; the current `backend/tests/conftest.py` uses a per-test SQLite file. The live provider gate is explicit opt-in: `just api-test-live-providers`.

Real-provider, capacity and frozen model evaluations apply when required by the task contract or the claim being made, with the appropriate environment, authorization and resource isolation. Report actual commands, results and unverified items. Local checks do not establish a full release pass. Completion criteria are in [AGENTS.md](AGENTS.md#completion).

## Documentation Style

Official docs, release notes, PR descriptions, and contribution guidance should stay concrete and verifiable. Avoid templated delivery copy:

- Do not use empty contrast patterns such as "This is not ..., but ..." or "not ..., but ...".
- Do not use "establishes the main loop" or promotional "first ..., then ..." scaffolding to describe progress.
- Chinese docs should also avoid "这不是……而是……", "不是……而是……", "先把……打通", and promotional "先……再……" scaffolding.
- Keep real technical sequencing when it matters, such as command order, migration steps, auto-save before run, or troubleshooting steps.
- State current facts and verified results; label future direction as unimplemented or planned.

## Code Conventions

- The business backend is vertically sliced under `backend/src/productflow_backend/`, in four layers: `domain/` (pure business rules), `application/` (use-case orchestration), `infrastructure/` (DB, providers, storage, queue), and `presentation/` (FastAPI routes and DTOs). Dependencies point inward, and `domain/` imports no framework. The detailed conventions live in [python/AGENTS.md](python/AGENTS.md).
- Provider SDK calls stay in `infrastructure/image/` and `infrastructure/text/`; routes do not call providers directly.
- Frontend API requests are centralized in `web/src/lib/api.ts`, and DTO types are centralized in `web/src/lib/types.ts`.
- Database schema changes go through Alembic migrations under `backend/alembic/versions/`, with constraints added via `op.execute()`; the production path does not use `create_all`.
- Changes involving upload, storage, secrets, or provider keys should consider security boundaries first.

## Commits and PRs

Prefer one focused topic per PR. The PR description should include:

- User-visible changes.
- Key implementation notes.
- Whether migrations or configuration changes are included.
- Verification commands run and their results.
- Screenshots or recordings for UI changes, when applicable.

Formal version tags use annotated tags with bilingual Chinese/English messages. The tag message should include release positioning, main contents, verification commands, and explicit boundaries; do not keep one-off release-preparation checklists as repository docs. Suggested format:

```text
ProductFlow vX.Y.Z

中文：
<一句话版本定位>

包含：
- ...

已验证：
- ...

边界：
- ...

English:
<One-sentence release positioning>

Includes:
- ...

Verified:
- ...

Boundaries:
- ...
```

## Engineering Knowledge

`AGENTS.md` holds repository and layer-specific engineering constraints, `CONTEXT.md` records current domain boundaries.
`docs/adr/` is a historical archive. Product requirements and PRDs use GitHub Issues; delegated execution contracts and status live in task files in the [local public task pool](docs/audits/tasks/README.md), with the board as a synchronized index. Direct fixes need no ticket. Git status establishes actual changes and commit ownership.
