# ProductFlow Migration Roadmap

Calibration date: 2026-11-29. The single governing outline here is the **P0–P6 phased route for moving the business backend from Go back to Python**. Current implementation facts live in [`ARCHITECTURE.en.md`](ARCHITECTURE.en.md), available user operations live in [`PRD.en.md`](PRD.en.md) and [`USER_GUIDE.en.md`](USER_GUIDE.en.md), and phase scope plus porting mappings live in [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md). Task cards are registered on the [`audits/tasks/`](audits/tasks/README.md) board, and business-group charters live in [`audits/README.md`](audits/README.md).

The upstream directional items (payments, teams, placement, video, Kubernetes) are retained in section 9, all marked "evaluated after the migration completes", and they do not consume implementation capacity before P6 closes.

## 1. Route Overview

### 1.1 The Migration Baseline

| Item | Conclusion |
|---|---|
| Base | The Python/FastAPI version from `origin/main` |
| Target | 1:1 alignment with the full Go capability set of `origin/codex/development` (241 sealed routes plus 4 `/v1` routes) |
| Frontend | Reuse the Go branch's `web/` (73,974 lines of React 19 + React Flow + TanStack Query), rewritten never |
| Agent runtime | Reuse the Go branch's `agent-service/` (Node 22 + Pi SDK), rewritten never. Python has no Pi SDK equivalent |
| Provider adapter layer | The JS adapter layer in the repository's `legacy/vue-node/` (`shared/adapters/` + `server/src/adapters/`, roughly 800 lines) is ported to Python |
| `/v1` open API | Implemented in Python; the Go branch has no such layer |
| Multi-tenancy | Members under a merchant, beyond upstream scope (upstream removed the membership table in 2026-08) |
| Billing | Quota metering in internal units only, with no real payment integration |
| Queue | Dramatiq + Redis broker retained; semantically equivalent to the Go-side River, mechanically different |

"All Python" refers to an all-Python business backend. Three exceptions are hard constraints: the frontend is React/TypeScript, the Agent runtime is Node because the Pi SDK ships only for Node, and WebP encoding for delivery rendering uses Pillow's webp capability.

### 1.2 Phase Summary

| Phase | Theme | Status |
|---|---|---|
| P0 | Repository merge and skeleton | In progress. The directory merge is largely complete; removing `go/` and switching the command sections is not |
| P1 | Nine-vendor adapter layer + `/v1` open API + multi-tenancy | Not started |
| P2 | schema-v3 graph engine | Not started; the single largest block |
| P3 | Three-layer media + global media library + recipes + delivery + local edit + visuals and brands | Not started |
| P4 | Iterative image session alignment + Agent integration | Not started |
| P5 | Quota + Operator + evaluation + release | Not started |
| P6 | 1:1 alignment acceptance | Not started; the drift regression and the per-capability sign-off close here |

Every phase is independently deliverable and independently acceptable. A later phase depends on the external contract of an earlier phase, never on its internal structure.

## 2. P0 Repository Merge and Skeleton

### 2.1 Scope

1. Merge the Go branch's `web/`, `agent-service/`, `contracts/`, `evals/`, `ops/`, `release/`, `scripts/`, `justfile`, and `docker-compose*.yml` into this repository and switch them to the Python command sections.
2. Adopt and rewrite the Go wording in the root `AGENTS.md`, `web/AGENTS.md`, and `.cursor/rules/`; rewrite `go/AGENTS.md` as `python/AGENTS.md`.
3. Establish the board at `docs/audits/tasks/`.
4. Move the legacy Vue/Node assets into `legacy/vue-node/`, keeping the JS adapter layer from `shared/` and `server/` as a porting source until the port completes, then archiving it.
5. Rewrite `docs/ARCHITECTURE.md`, `PRD.md`, `USER_GUIDE.md`, and `ROADMAP.md` against the Python baseline.
6. Remove the `go/` directory.

### 2.2 Acceptance criteria

- `just docs-check` passes: the route table matches ARCHITECTURE, the board protocol is self-consistent, and repository-internal links resolve.
- `docker compose up` starts PostgreSQL, Redis, the Python API, and Web, and `/healthz` returns 200.
- `pnpm --dir web test:run` and `just web-build` pass, with zero frontend changes.
- Every Go command section in `justfile` and `docker-compose*.yml` is replaced by Python command sections, keeping `web-*`, `agent-service-*`, and `docs-check`.

### 2.3 Dependencies

No earlier phase. The `docs-check` code owner paths still point at upstream Go package directories that have not been merged; they switch to Python paths within this phase.

## 3. P1 Nine-Vendor Adapter Layer + `/v1` Open API + Multi-Tenancy

### 3.1 Scope

**P1a Identity and merchants**: 7 tables — `merchants`, `users`, `auth_sessions`, `registration_challenges`, `password_recovery_challenges`, `merchant_members`, `api_keys`; email registration with real SMTP/IMAP send-and-receipt verification, login, password change, recovery, logout, session listing and revocation; membership CRUD with the role matrix (`owner` / `admin` / `operator` / `viewer`); the `scope_merchant()` rework and cross-merchant 404; authentication rate limiting on a Redis atomic fixed window.

**P1b Nine-vendor adapter layer**: `profiles.py`, `context.py`, `request.py`, `resolve_path.py`, `resolution.py`, and `capability.py` under `infrastructure/image/vendor/`; 9 vendors / 10 modes / 21 models; model-level capability overrides land in a dedicated model capability table; `factory.py` expands to 9 vendors and connects to the `GenerationSpec` mapping; each of the three business surfaces (Graph, Chat, LocalEdit) gets an adapter entry point; the JS-side unit tests port 1:1 into pytest.

**P1c `/v1` open API**: 4 endpoints plus `api_keys` authentication, cross-vendor same-name models resolved by sorting channels on `enabled` and `priority` and taking the first, the OpenAI-format error envelope, and `/v1/usage` wired to usage records.

### 3.2 Acceptance criteria

- pytest is green.
- `/v1/images/generations` reaches at least 3 vendors with real provider keys.
- The capability matrix of the 21 models matches the JS version field by field, using one shared JSON fixture as the golden comparison.
- Two merchants cannot see each other's data; cross-merchant access returns 404.
- `/v1` image requests travel the quota deduction path and write a quota event record.
- Email registration works in a real browser against real SMTP/IMAP: code delivery succeeds, mail leaves through SMTP and arrives via IMAP, registration lands on `/products`, replaying the old code returns 410, and password login returns 200.

### 3.3 Dependencies

- Depends on P0's directory merge and command-section switch.
- The `/v1` quota deduction acceptance depends on the quota ledger. The 5 quota tables are listed under P5 in the migration plan, which leaves a timing gap: when P5 has not run yet, this acceptance item uses the `insufficient_quota` (429) response as an equivalent criterion, and positive quota recording closes in P5.
- Cross-merchant 404 depends on the P1a membership table, and the `/v1` merchant scope depends on the same table.

## 4. P2 schema-v3 Graph Engine

### 4.1 Scope

This phase is the single largest block of work.

1. 11 `workflow_graph_*` tables plus `workflow_operation_groups`, with CHECK constraints, PG enums, partial unique indexes, and foreign keys translated into Alembic `op.execute()` calls.
2. Node Catalog: 6 node types, 5 port roles, the `accepts` matrix, `config_fields`, and `document_actions`.
3. 12 Graph Command operations plus `ParseChangeSet` (`extra=forbid`), apply / invert, revision, stale rebase, and undo / redo.
4. `RunScope` (graph / node / to_node / selection), leases (35 minutes, 5-minute renewal), and generation admission.
5. Compile context reads only incoming edges; artifacts stay immutable; provider effects; run event SSE.
6. The contract layer provides the full `/api/v3/products/{id}/workflows/*` set, plus proposal, confirmation, and discard.

### 4.2 Acceptance criteria

- The behavior tests of the Go branch's `internal/graph` are translated to pytest one by one and pass: apply / invert / rebase / lease / recovery / compile context.
- The frontend canvas works with zero frontend changes.
- The endpoint set of `/api/v3/products/:id/workflows/*` matches the Go branch.

### 4.3 Dependencies

- Depends on P1's merchant scope so that graph runs carry merchant ownership.
- The topology sort and readiness algorithms already present in `domain/workflow_rules.py` serve as an implementation starting point.
- The frontend implements the canvas against the Go contract, so Python-side behavior must be reconciled with the frontend case by case. That risk is verified against the real frontend starting in P1 rather than waiting for this phase.

## 5. P3 Three-Layer Media + Global Media Library + Recipes + Delivery + Local Edit + Visuals and Brands

### 5.1 Scope

1. Media layers and variants: `MediaObject` validation and compensating deletion; media tables such as `product_image_assets`.
2. Global media library: 9 tables covering folder, tag, archive, provenance, and revision, plus organization Drafts.
3. Recipes: the 3 tables `workflow_recipes`, `workflow_recipe_versions`, and `workflow_recipe_applications`, supporting save, preview, apply, and conflict handling.
4. Delivery: `DeliverySpec`, `delivery_rendition_jobs`, `delivery_adoption_versions`, `delivery_adoption_slots`, quality confirmation, and ZIP export. The preset catalog holds Taobao/Tmall hero 3:4 (1200×1600), JD hero 1:1 (1200×1200), Amazon hero 1:1 (1200×1200), detail portrait 3:4 (1200×1600), and scene landscape 4:3 (1600×1200). Delivery is deterministic rendering and triggers no new image model call.
5. Local edit: 4 `local_image_edit_tasks` tables covering mask geometry, provider reconciliation, and adoption.
6. Visual systems and brands: `visual_systems`, `visual_system_versions`, `product_visual_selections`, and `brands`, with version inheritance resolution.
7. `image_gallery_entries` is deleted once the global media library lands, replaced by `media_library_assets`.

### 5.2 Acceptance criteria

- The frontend `/media-library` page and the delivery and recipe pages of `/products/:productId` work with zero frontend changes.
- A persisted delivery adoption snapshot does not change on rerun, and ordinary unadopted results are never deleted automatically.
- A failed local edit does not replace the node's current result, and the new result keeps its provenance.
- WebP encoding for delivery renditions is probed through Pillow's webp capability, falling back to another format when the capability is absent.

### 5.3 Dependencies

- Depends on P2's schema-v3 graph. Recipe save and apply are built on the live schema-v3 graph.
- Depends on P1's merchant scope so that the library and delivery are isolated per merchant.
- WebP encoding for delivery rendering is one of the three hard boundaries; the encoding approach is verified within this phase.

## 6. P4 Iterative Image Session Alignment + Agent Integration

### 6.1 Scope

1. Align `image_sessions` semantics with Go: PostgreSQL as authority, candidate batches, progress heartbeat, and unknown results that are never retried; add the `/events` SSE endpoint.
2. `application/agent/`: 12 agent tables, Turn projection, journal, execution lease, checkpoint, effect reconciliation, and question/answer.
3. Align the 56 routes under `/api/internal/v1/*` 1:1, keeping `agent-service` unchanged.
4. Agent Turn SSE and paginated gap-filling.

### 6.2 Acceptance criteria

- `agent-service` connects to the Python backend as-is, with no change to it.
- `just agent-evals-live` (L1) passes.
- The iterative image session SSE matches the frontend consumption code, and the frontend progress bar works.
- The Agent journal, lease, fencing, and effect reconciliation pass after translating the Go branch's `internal/agent` tests one by one as the golden standard.

### 6.3 Dependencies

- Depends on P2's graph runs and SSE infrastructure.
- Depends on P3's local edit and delivery, because the Agent tools need to submit those three kinds of task.
- The premise that `agent-service` stays unchanged holds once the Python side supplies the 56 internal routes it expects. Before this phase, `agent-service` has no backend to connect to.

## 7. P5 Quota + Operator + Evaluation + Release

### 7.1 Scope

1. 5 quota tables: `merchant_quota_accounts`, `merchant_quota_holds`, `merchant_quota_events`, `quota_price_versions`, and `quota_price_entries`; deduction points cover graph runs, iterative image sessions, local edits, and Agent Turns across four entry points; manual adjustment and expiry of unresolved holds.
2. Operator cross-merchant console: 13 routes under `/api/ops/*` plus `operator_product_actions`.
3. Evaluation wiring: L0 contract tests, L1 running real models, L2 rewritten as pytest, and L3/L5 reusing the agent-service side.
4. The `release/` N→N+1 upgrade contract: precheck → backup → pin swap → migrate → smoke.

### 7.2 Acceptance criteria

- `just release-dry-run` and `release-upgrade` rehearsals pass.
- All 4 deduction points record to the ledger and can be reconciled; unknown results enter the unresolved bucket and release the reservation at expiry.
- Operator cross-merchant operation records retain the actual operator, the target, the time, and the confirmed or unknown outcome.
- Every L0–L6 evaluation entry point runs.

### 7.3 Dependencies

- Depends on the completion of all business domains in P1–P4, because quota covers four deduction points and evaluation covers every capability domain.
- The positive quota recording for P1's `/v1` closes in this phase.

## 8. P6 1:1 Alignment Acceptance

### 8.1 Scope

1. The drift regression for `contracts/http-routes.json`: the Python route registry matches the 241 sealed routes plus 4 `/v1` routes, with any extra entries inside an explicit allowlist.
2. Sign off the per-capability comparison table item by item, covering every row in [`ARCHITECTURE.en.md`](ARCHITECTURE.en.md) §5.1.
3. Capacity and failure-recovery evidence, referencing `scripts/saas_capacity/`.
4. Align the 5 sealed actor names: `run_workflow_graph_run`, `run_image_session_generation_task`, `run_delivery_rendition_job`, `run_local_image_edit_task`, and `run_agent_turn_sync`.
5. Land the dispatcher as an independent process for 5-domain business recovery.

### 8.2 Acceptance criteria

- The drift regression is a required CI gate.
- The per-capability comparison table has no unchecked items.
- Capacity and failure-recovery experiments have reproducible run evidence.
- Every frontend page works against the Python backend, and the in-product `/help` projection is synced with `USER_GUIDE.en.md`.

### 8.3 Dependencies

- Depends on the completion of P0 through P5.
- The drift allowlist mechanism follows the Go branch's `routes_contract_test.go`; the 4 `/v1` routes fall outside the sealed snapshot, so `contracts/http-routes.json` needs extending and its exception list needs updating.

## 9. Directions Evaluated After the Migration Completes

The items below come from the upstream product direction and stay in the roadmap so they can be re-ranked after P6. They are not implemented during the migration and are not prerequisites for P0–P6 acceptance.

| Direction | Original upstream idea | Points to evaluate after the migration |
|---|---|---|
| Payments and settlement | Plans, payment confirmation, orders, refunds, and reconciliation for a publicly billed site | Current quota metering uses internal units only. Real payments need a fixed currency and minimum unit, webhook verification, idempotency, and out-of-order reconciliation contracts, and must not book revenue from a browser success page |
| Teams and multi-organization | Workspace switching, member invitations, and Owner/Editor/Viewer roles | This project restores and extends the membership model in P1, with the role matrix `owner` / `admin` / `operator` / `viewer`. Workspace switching and multiple organizations stay unimplemented, and a public style market, cross-merchant sharing, and automatic recommendation each need their own permission and licensing contracts |
| Placement and channel publishing | One-click publishing to ecommerce and advertising platforms | The current boundary is file delivery. Platform presets are versioned specification suggestions and carry no promise of platform review approval. Automatic publishing requires credential custody and review-liability boundaries on each platform |
| Video generation | Short-video pipelines and video editing | Only still images are in scope. Video is a separate execution chain and delivery format, sequenced after the image chain closes |
| Kubernetes / Helm orchestration | Multi-replica and multi-host deployment | The first release shape is a single-host Compose deployment. Multiple replicas require shared media consistency and support-scope evidence, and running two APIs in staging does not establish horizontal scaling |

Other retained directional items: object storage as a second deployment contract, merchant-supplied provider keys, small-batch parameterized production, multi-language layout adaptation, dedicated chains for high-risk categories such as apparel, and a complete valid development package for self-evolution. Each is maintained in its business-group charter under [`audits/`](audits/README.md).

## 10. Risk Register

| # | Risk | Probability | Impact | Countermeasure |
|---|---|---|---|---|
| R1 | Total volume exceeds expectations (Go 87k lines → Python estimated at 130k lines) | High | High | Deliver each phase independently; re-estimate P2 and beyond after P1 against the actual rate; P2 is the largest single block and can be split into "Catalog + ChangeSet + apply, then runs/lease/SSE" if needed |
| R2 | Agent semantic drift (unknown / lease / fencing / effect reconcile) | High | High | Use the Go branch's `internal/agent` tests as the golden standard and translate them one by one; build equivalence tests for the journal pure-function layer first |
| R3 | Contract drift (241 routes + SSE + error bodies) | High | High | `contracts/` is the single source of truth, and the drift test is a required CI gate |
| R4 | The multi-member model conflicts with the upstream direction that removed it | Medium | Medium | Record the design rationale separately; do not assume that part can be synced with upstream |
| R5 | Queue mechanism differences cause inconsistent recovery semantics | Medium | Medium | Align recovery logic with the 5-domain Go semantics; write fault-injection tests referencing `scripts/saas_capacity/run_fault_recovery.py` |
| R6 | A single large Alembic explosion | Medium | Medium | Migrate in phases with one head per phase; run `just api-test` after each phase |
| R7 | The zero-change frontend assumption breaks | Medium | Medium | Start contract reconciliation against the real frontend in P1 rather than waiting for P2 |
| R8 | Upstream sync is lost | Medium | Medium | Keep the upstream branch as a remote; periodically diff behavior differences and backfill |
| R9 | WebP encoding is unavailable on the Python side | Low | Medium | The Python version already depends on Pillow; `PIL.features.check("webp")` decides the extension, falling back to another format when the capability is absent |
| R10 | The upstream Go branch is itself unfinished | High | Medium | Do not treat unfinished capability as a contract; 1:1 alignment targets behavior semantics rather than the upstream's incomplete state |

## 11. Documentation Ownership

- [`docs/adr/`](adr/) is a **historical decision archive**. Read it when historical traceability requires it; it is neither a prerequisite for modification nor the current design basis. This round adds no ADR. The index of existing ADR numbers and filenames lives in [`docs/README.md`](README.md).
- Current implementation facts live in [`docs/ARCHITECTURE.md`](ARCHITECTURE.md), including the "migration status" comparison table.
- Phase scope and porting mappings live in [`docs/PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md).
- Task cards and claim status live on the [`docs/audits/tasks/`](audits/tasks/README.md) board, and business-group charters live in [`docs/audits/README.md`](audits/README.md).
- The license is MIT ([`../LICENSE`](../LICENSE)). This round leaves the license unchanged and introduces no enterprise licensing scheme. The product name remains ProductFlow.
