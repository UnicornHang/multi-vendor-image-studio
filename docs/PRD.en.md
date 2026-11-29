# ProductFlow PRD

> **Migration status**: this document describes the **current implementation** and the **migration-period target** as of 2026-11-29. The business backend is moving from Go back to Python: `backend/` is the Python 3.12 / FastAPI base; `web/`, `agent-service/`, `contracts/`, `evals/`, `ops/`, `release/`, and `scripts/` are adopted from the Go branch with zero changes. Phase breakdown lives in [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md); implementation facts live in [`ARCHITECTURE.md`](ARCHITECTURE.md). Only verified capabilities appear under "Current capabilities"; unbuilt items appear under "Target capabilities" with their landing phase.

## 1. Product Position

ProductFlow is an ecommerce product-material workbench. Merchants supply real product references and delivery goals; the workbench orchestrates generation on an editable, executable, reusable product-image production flow, producing hero images, selling-point images, specification images, SKU images, scene images, and detail images, then exports delivery renditions that meet channel requirements.

The target product form is a self-hostable multi-merchant SaaS: one deployment serves multiple merchants, and the project operator also runs the same product as a managed service. An ordinary account owns one merchant; a platform administrator operates across merchants through explicit target-merchant authorization.

The repository is currently in an **architecture-migration period**. The frontend `web/`, the Agent runtime `agent-service/`, and the machine-readable contracts `contracts/` are in place, adopted from the Go branch with zero changes. The business backend `backend/` is the Python base and already carries the product main chain, iterative image sessions, the legacy DAG workflow, provider configuration, and the gallery. The `/api/v2`, `/api/v3`, `/api/media-library`, `/api/ops`, and `/api/account` routes the frontend depends on are provided by the Python backend across P1–P5; the 56 `/api/internal/v1/*` routes `agent-service` depends on arrive in P4. The migration period accepts breaking changes, and following this baseline may require recreating the database and storage.

### 1.1 Current Identity and Scope Boundary

Authentication today is a **single administrator key** gate: a successful `ADMIN_ACCESS_KEY` comparison writes a `session` cookie, and the remaining 6 route groups mount the `require_admin` dependency; delete operations additionally mount `require_deletion_enabled`, and the settings page has its own `SETTINGS_ACCESS_TOKEN` unlock gate. The repository has no `users`, `merchants`, or membership tables, and no email registration flow. Merchant isolation, the membership role matrix, quota metering, and the Operator cross-merchant console belong to P1/P5.

When `admin_access_required` is off, requests pass through directly. That switch exists for local development.

### 1.2 Target Users

- Independent merchants who repeatedly produce ecommerce images.
- Designers who need direct control over prompts, references, aspect ratio, quality, and delivery size.
- Users who want Agent-led requirement clarification while keeping a visual workflow editor.

## 2. Current Capabilities

The capabilities below are verified in the Python backend and covered by `backend/tests/`.

### 2.1 Login and Session

- `POST /api/auth/session` submits the administrator key in exchange for a session; `GET /api/auth/session` queries session state; `DELETE /api/auth/session` signs out and clears the cookie.
- The session cookie is named `session`, issued and validated by `ClockStableSessionMiddleware`, whose timestamp uses a monotonic clock so a wall-clock jump cannot expire a session early.
- Every response carries `x-request-id`; an incoming `x-request-id` header value is reused.

### 2.2 Product Creation and Facts

The product main chain spans 5 tables: `products`, `source_assets`, `creative_briefs`, `copy_sets`, `poster_variants`, across 11 endpoints.

- `POST /api/products` creates a product: the form submits name, category, price, product description, a main image and reference images, with optional canvas template and template language; main and reference images both pass upload validation.
- `GET /api/products` and `GET /api/products/{product_id}` read the list and the detail; the list supports state filtering and pagination.
- `POST /api/products/{product_id}/reference-images` appends reference images; `DELETE /api/source-assets/{asset_id}` deletes a reference image.
- `PATCH /api/copy-sets/{copy_set_id}` edits copy; `POST /api/copy-sets/{copy_set_id}/confirm` confirms the copy and advances the state.
- `GET /api/products/{product_id}/history` reads the product history.
- `GET /api/posters/{poster_id}/download` and `GET /api/source-assets/{asset_id}/download` download renditions and source assets, with a `variant` query parameter returning the `original` / `preview` / `thumbnail` variants.
- `DELETE /api/products/{product_id}` deletes a product, subject to the site deletion switch and business restrictions.

Upload validation runs before persistence: the declared MIME type must be in the allowlist, the byte count must stay under the limit, the content must decode as an image, the real format must be in the allowlist, the real format and the declared `Content-Type` must agree, and both pixel count and reference-image count must stay under their limits. Violations return 415 / 413 / 400 respectively.

### 2.3 Iterative Image Sessions

Iterative image generation spans 4 tables: `image_sessions`, `image_session_assets`, `image_session_rounds`, `image_session_generation_tasks`, across 13 endpoints.

- `GET /api/image-sessions` and `POST /api/image-sessions` list and create sessions; `GET/PATCH/DELETE /api/image-sessions/{image_session_id}` read, rename, and delete a session.
- `GET /api/image-sessions/{image_session_id}/status` queries progress.
- `POST /api/image-sessions/{image_session_id}/reference-images` appends context references; `DELETE /api/image-sessions/{image_session_id}/reference-images/{asset_id}` removes one.
- `POST /api/image-sessions/{image_session_id}/generate` submits a round: prompt, size, candidate count, branch base, selected reference assets, and tool options.
- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/retry` and `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/cancel` retry and cancel a task.
- `POST /api/image-sessions/{image_session_id}/assets/{asset_id}/attach-to-product` moves a candidate into a product library; `GET /api/image-session-assets/{asset_id}/download` downloads a candidate.

PostgreSQL is the business authority: the durable task row moves through `queued → running → succeeded/failed/cancelled`, and also carries `attempts`, `is_retryable`, `progress_phase`, `provider_response_id`, and `failure_reason`. Dramatiq only carries delivery attempts.

### 2.4 Legacy DAG Workflow Graph

The legacy workflow spans 5 tables: `product_workflows`, `workflow_nodes`, `workflow_edges`, `workflow_runs`, `workflow_node_runs`, across 19 endpoints. Node types are `product_context`, `reference_image`, `copy_generation`, `image_generation`.

- `GET /api/products/{product_id}/workflow` and `GET /api/products/{product_id}/workflow/status` read the workflow and its state.
- `GET /api/workflow/canvas-templates` lists canvas templates; user template groups can be created, changed, and deleted: `POST /api/products/{product_id}/workflow/user-template-groups`, `PATCH /api/workflow/user-template-groups/{template_id}`, `DELETE /api/workflow/user-template-groups/{template_id}`.
- Nodes and edges: `POST /api/products/{product_id}/workflow/nodes`, `POST /api/products/{product_id}/workflow/template-groups`, `POST /api/products/{product_id}/workflow/node-groups/duplicate`, `PATCH /api/workflow-nodes/{node_id}`, `PATCH /api/workflow-nodes/{node_id}/copy`, `POST /api/workflow-nodes/{node_id}/image`, `POST /api/workflow-nodes/{node_id}/image-source`, `POST /api/products/{product_id}/workflow/edges`, `DELETE /api/workflow-edges/{edge_id}`, `DELETE /api/workflow-nodes/{node_id}`.
- Runs: `POST /api/products/{product_id}/workflow/run` starts a run, `POST /api/products/{product_id}/workflow/runs/{run_id}/cancel` cancels it, `POST /api/products/{product_id}/workflow/runs/{run_id}/retry` retries it.

A node has at most one active execution at a time, guaranteed by a partial unique index on `workflow_node_runs`. This workflow is retained as the reference implementation until schema-v3 lands.

### 2.5 Provider Configuration

Provider configuration is stored in two layers: the archive `provider_profiles` and the binding `provider_bindings`.

- A profile holds a name, `provider_type` (`openai_compatible` / `google_gemini`), `base_url`, `api_key`, a capability list, default models, extra configuration, and an enabled state.
- A binding points to a profile per purpose and holds model-level settings; a unique index on `provider_bindings.purpose` binds one provider to one purpose. The current purpose enumeration is `text` and `image`.
- When a profile is disabled, the binding is missing, or the model list is empty, the resolution layer returns an explicit configuration error and does not silently fall back to mock.
- Profiles declare capabilities through `capabilities_json`, with the values `text_responses`, `image_responses`, `image_images`, and `image_google_gemini`.
- Implemented providers: `mock` (local stub), `openai_responses`, `openai_images`, and `google_gemini_image` for images, plus `mock` and `openai` for text. The image provider call timeout is controlled by `workflow_image_generation_provider_timeout_seconds` (default 900 seconds).
- Runtime settings override the same-named environment variable defaults through the `app_settings` key-value table, with database values taking precedence; `ensure_provider_config_bootstrapped` migrates the legacy `text_*` / `image_*` environment keys into profiles and bindings on first start.

The settings page exposes 13 endpoints under `/api/settings`: `GET /lock-state`, `POST /unlock`, `GET /`, `GET /provider-config`, `GET /export`, `POST /import/preview`, `POST /import`, `POST /provider-profiles`, `PATCH /provider-profiles/{profile_id}`, `DELETE /provider-profiles/{profile_id}`, `PATCH /provider-bindings/{purpose}`, `GET /runtime`, `PATCH /`.

`api_key` is read and written as a secret only. It is never echoed, never exported, and never written to ordinary logs.

### 2.6 Gallery and Generation Queue Overview

- `GET /api/gallery` and `POST /api/gallery` manage `image_gallery_entries`; the save entry point files an iterative-image candidate into the gallery.
- `GET /api/generation-queue` summarizes queued and running occupancy for workflows and iterative image generation.

### 2.7 Local Help

The `/help` page provides in-product help, and its content is a projection of [`USER_GUIDE.en.md`](USER_GUIDE.en.md). The frontend page is in place, adopted with zero frontend changes; the authoritative operation manual is `USER_GUIDE.en.md`.

### 2.8 Reliability and Capacity

- The queue uses Dramatiq with a Redis broker and currently 3 actors: `run_product_workflow_run`, `run_product_workflow_node_run`, and `run_image_session_generation_task`.
- Actors always run with `max_retries=0`; the application layer writes business failure states into durable rows and persists them.
- The recovery entry points `recover_unfinished_workflow_runs` and `recover_unfinished_image_session_generation_tasks` are called from the API startup lifespan and the worker startup path; with `reset_stale_running=True`, running rows past the threshold are reset to queued and re-enqueued.
- The generation admission ceiling is enforced centrally by `application/admission.py`; `generation_max_concurrent_tasks` defaults to 3.
- When the queue is unavailable the API returns `QUEUE_UNAVAILABLE_DETAIL`, and the task row stays `queued` for the recovery scan.
- Provider errors are classified into 9 categories: `rate_limit`, `quota`, `content_policy`, `connection`, `timeout`, `provider_5xx`, `unsupported_parameters`, `bad_request`, and `unknown`, each with a `retryable` flag and a `retry_hint` (`retry_later` / `revise_input` / `check_settings`).
- Failure reasons pass through a regex filter before they are written, removing API keys, tokens, authorization headers, base URLs, prompts, URLs, temporary paths, and stack traces.

## 3. Target Capabilities

Nothing in this section is implemented yet; each item carries its landing phase. Phase scope and wording live in [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md).

### 3.1 Nine-Vendor Adapter Layer (P1)

The JS adapter layer in the repository's `legacy/vue-node/` is ported to Python: `infrastructure/image/vendor/` provides 9 vendors / 10 modes / 21 models, covering MiniMax, OpenAI, Doubao (Ark), SiliconFlow, Zhipu, Tongyi Wanxiang, Stability, Gemini, and custom. Mode-level capabilities (aspect ratio, resolution tier, quality, seed, negative mode, response format) keep the existing index conventions, and model-level capability overrides land in a dedicated model capability table, replacing the current practice of storing them in the profile JSON.

### 3.2 `/v1` Open API (P1)

Four endpoints: `POST /v1/images/generations` (OpenAI-compatible generation), `GET /v1/models` (cross-vendor model registry and capability matrix), `GET /v1/providers` (channel list without secrets), `GET /v1/usage` (usage statistics). Authentication uses a third identity type from the `api_keys` table; `/v1/*` does not mix with the browser cookie session, and its error envelope stays separate from the internal `{"detail":"..."}` shape.

### 3.3 Merchant and Membership Multi-Tenancy (P1)

Three tables — `merchants`, `users`, `merchant_members` — plus a role matrix (`owner` / `admin` / `operator` / `viewer`). Scope resolution reads the set of merchants the current user can reach from the membership table; cross-merchant access returns 404 to prevent enumeration.

### 3.4 Email Registration and Password Recovery (P1)

Three tables — `registration_challenges`, `password_recovery_challenges`, `auth_sessions` — plus a six-digit code flow verified through real SMTP/IMAP delivery and receipt, authentication rate limiting, session listing, and revocation. The registration transaction creates an ordinary account, its own merchant, and trial quota.

### 3.5 Quota Metering (P5)

5 quota tables (`merchant_quota_accounts`, `merchant_quota_holds`, `merchant_quota_events`, `quota_price_versions`, `quota_price_entries`) plus 4 deduction points (graph run, iterative image session, local edit, Agent). The billing unit is an internal unit; the system meters quota only and takes no real payment or settlement.

### 3.6 schema-v3 Canvas (P2 for graph nodes and edges; P3 for recipes)

11 `workflow_graph_*` tables plus `workflow_operation_groups`. The Node Catalog owns 6 node types, 5 port roles, the `accepts` matrix, `config_fields`, and `document_actions`; the 12 Graph Command operations and `ParseChangeSet` provide apply / invert / revision / stale rebase / undo / redo; the run scope covers graph / node / to_node / selection, with leases and generation admission. Recipes (saving and applying a whole graph, a group, or a selection) land in P3.

### 3.7 Global Media Library (P3)

A three-layer media model (`MediaObject`, `ProductImageAsset`, `MediaLibraryAsset`) plus 9 global-library tables supporting folders, tags, archive and restore, provenance snapshots, and organization Drafts.

### 3.8 Delivery Templates (P3)

`DeliverySpec` together with `delivery_rendition_jobs`, `delivery_adoption_versions`, and `delivery_adoption_slots`. The preset catalog holds 5 channel slots: Taobao/Tmall hero 3:4 (1200×1600), JD hero 1:1 (1200×1200), Amazon hero 1:1 (1200×1200), detail portrait 3:4 (1200×1600), and scene landscape 4:3 (1600×1200). Delivery is deterministic rendering; it triggers no new image model call and never replaces the generated source image.

### 3.9 Conversational Agent (P4)

The `agent-service` Node 22 + Pi SDK runtime stays unchanged; the Python side adds the 56 `/api/internal/v1/*` routes, 12 agent tables, Turn projection, journal, execution lease, checkpoint, and effect reconciliation, plus Agent Turn SSE and paginated gap-filling.

### 3.10 Local Edit (P3)

4 `local_image_edit_tasks` tables plus mask geometry, provider reconciliation, and adoption. Edit results keep their provenance, and a failure does not replace the node's current result.

### 3.11 Visual Systems and Brands (P3)

Four tables — `visual_systems`, `visual_system_versions`, `product_visual_selections`, `brands` — plus version inheritance resolution. The inheritance order is explicit per-product override, selected visual system version, brand version, then product defaults.

## 4. Current Pages

The frontend pages are in place (adopted from the Go branch with zero changes), and some of them depend on routes the Python backend provides across P1–P5. The "Current" column below states the availability of each page against the current backend.

| Page | Description | Current |
|---|---|---|
| `/login` | Administrator key login | Available |
| `/home` | Feature navigation after login | Available |
| `/products` | Product list and filters | Available |
| `/products/new` | Product creation form | Available |
| `/products/:productId` | Product workbench (canvas, run history, library) | Migrating; the workbench canvas is unavailable |
| `/image-chat` | Iterative image sessions | Available |
| `/media-library` | Global media library | Migrating; unavailable |
| `/settings` | Provider profiles and runtime settings | Available |
| `/help` | In-product help | Available |
| `/account` | Own account | Migrating; unavailable |
| `/password-recovery` | Public email recovery | Migrating; unavailable |
| `/ops` | Administrator merchant directory | Migrating; unavailable |
| `/ops/merchants/:merchantId` | Administrator merchant products, jobs, and quota | Migrating; unavailable |
| `/ops/merchants/:merchantId/products/:productId` | Administrator product facts and authorized media | Migrating; unavailable |
| `/products/new/agent` | Redirects to `/products/new` | Available |

## 5. Product Contracts

These contracts hold in the current implementation:

- PostgreSQL is the authority for business state. Redis and Dramatiq carry delivery attempts only; the business terminal state never depends on the broker.
- Business rows and queue jobs share one transaction: accepting a business operation writes the business row and the delivery intent inside the same database transaction, and a message may leave the queue only after the transaction commits.
- An external call whose result cannot be proven stays `unknown`; it is not retried and success is not guessed.
- Provider profiles and bindings are the only entry point for provider configuration; a resolution failure returns an explicit error and never silently falls back to mock.
- Uploaded content passes type, size, decodability, real-format, and pixel validation before persistence; downloads locate storage paths by asset and never accept arbitrary file paths.
- Failure reasons pass through sensitive-information redaction before they are written.
- The idempotency key is fixed at acceptance time, and retries and recovery never change ownership.
- When queue delivery fails, the task row stays `queued` and the recovery scan re-enqueues it.

These contracts belong to the target state and land with their phases:

- User-confirmed structured facts outrank unconfirmed input, which outranks Agent image observations.
- Once a delivery adoption snapshot is persisted, a rerun does not change the historical adoption; ordinary unadopted results are never deleted automatically.
- The Agent conversation can be closed at any time; with it closed or never opened, canvas add, connect, inspect, run, undo, and recipes stay available.
- Workflow reuse comes only from recipes the user saved deliberately.

## 6. Non-Goals

- No real payment or settlement. Billing meters quota in internal units only.
- No automatic listing or ad placement; nothing is auto-published to ecommerce or advertising platforms.
- No video generation, and no dedicated virtual-try-on chain.
- No Kubernetes / Helm orchestration and no multi-region deployment; the first release shape is a single-host Compose deployment.
- No long-term compatibility readers, dual serializers, or 409 compatibility stubs for retired runtime models.
- No loading an entire product library into Agent context at once.
- No automatic classification and deletion of generated images the user dislikes.

## 7. Success Criteria

Acceptance criteria are given per migration phase. Every phase is independently deliverable and independently acceptable.

| Phase | Acceptance criteria |
|---|---|
| P0 Repository merge and skeleton | `docker compose up` starts PostgreSQL, Redis, the Python API, and Web, and `/healthz` returns 200; `pnpm --dir web test:run` and `just web-build` pass; `justfile` and `docker-compose*.yml` switch to the Python command sections; the `go/` directory is removed |
| P1 Adapter layer + open API + multi-tenancy | pytest is green; `/v1/images/generations` reaches at least 3 vendors with real provider keys; the capability matrix of the 21 models matches the JS version field by field; two merchants cannot see each other's data (cross-merchant 404); `/v1` deducts merchant quota and writes `merchant_quota_events`; email registration works in a real browser against real SMTP/IMAP |
| P2 schema-v3 graph engine | The behavior tests of the Go-side `internal/graph` are translated to pytest one by one and pass (apply / invert / rebase / lease / recovery / compile context); the frontend canvas works with zero frontend changes |
| P3 Three-layer media + library + recipes + delivery + local edit + visuals and brands | The frontend `/media-library` and the delivery and recipe pages of `/products/:productId` work with zero frontend changes; a delivery adoption snapshot does not change on rerun; a failed local edit does not replace the node's current result |
| P4 Image session alignment + Agent integration | `agent-service` connects to the Python backend as-is, with the 56 internal routes aligned 1:1; `just agent-evals-live` (L1) passes; the iterative image session SSE and the frontend work |
| P5 Quota + Operator + evaluation + release | All 4 deduction points record to the ledger and can be reconciled; the 13 `/api/ops/*` routes and `operator_product_actions` work; the L0–L6 evaluations are wired back; `just release-dry-run` and `release-upgrade` rehearsals pass |
| P6 1:1 alignment acceptance | The drift regression between the Python route registry and the 241 sealed routes plus 4 `/v1` routes in `contracts/http-routes.json` passes; the per-capability comparison table is checked item by item; capacity and failure-recovery evidence is complete |

Criteria that hold across all phases:

- Current code and documentation describe one online contract.
- The development baseline may still break compatibility; operating-data upgrades from the first stable release follow the `release/README.md` contract.
- Connected and unconnected capabilities are distinguishable in the documentation, and an unavailable page states the reason and the landing phase.
