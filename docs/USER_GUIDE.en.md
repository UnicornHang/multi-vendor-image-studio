# ProductFlow User Guide

This document is the authoritative source for **currently available operations**, covering the routes and page operations the Python backend provides. The business backend is moving from Go back to Python; pages that are not wired yet are listed in section 8 with their landing phase. The in-product `/help` page (`web/src/pages/HelpPage.tsx`) is the in-product projection of this document, and the synchronization arrangement is stated at the end. This document is optimized for repository search and troubleshooting.

## 1. Login

### 1.1 Administrator key login

1. Open `/login`, enter the administrator key `ADMIN_ACCESS_KEY`, and submit to establish a session.
2. The session is held by a `session` cookie; refreshing the page does not require re-entering the key.
3. Signing out calls `DELETE /api/auth/session`, which clears the session and deletes the cookie.

There are three session endpoints:

| Endpoint | Purpose |
|---|---|
| `POST /api/auth/session` | Submit the administrator key in exchange for a session |
| `GET /api/auth/session` | Query the current session state and whether a key is required |
| `DELETE /api/auth/session` | Sign out and clear the cookie |

The session cookie timestamp uses a monotonic clock, so a wall-clock jump cannot expire a session early. When the service does not enable `admin_access_required`, requests pass through directly; that state exists for local development and every protected route is reachable.

### 1.2 Behavior after sign-out

After signing out, protected pages such as `/products`, `/settings`, and `/image-chat` return unauthorized, and the frontend should return to `/login`. The current deployment has a single administrator identity, with no multi-account switching, membership roles, or merchant switching.

## 2. Settings Page

The settings page lives at `/settings`, mounted under the `/api/settings` prefix, with 13 endpoints.

### 2.1 Unlock

Some settings endpoints require unlocking first:

1. `GET /api/settings/lock-state` reports whether an unlock token is configured and whether the current session is unlocked.
2. `POST /api/settings/unlock` submits `SETTINGS_ACCESS_TOKEN` to unlock. A missing token returns 503; a mismatched token returns 401.
3. The unlock state is held in the session. `GET /api/settings`, `GET /api/settings/provider-config`, `GET /api/settings/export`, `POST /api/settings/import/preview`, `POST /api/settings/import`, `POST /api/settings/provider-profiles`, `PATCH /api/settings/provider-profiles/{profile_id}`, `DELETE /api/settings/provider-profiles/{profile_id}`, `PATCH /api/settings/provider-bindings/{purpose}`, and `PATCH /api/settings` all require an unlocked session.

### 2.2 Provider Profiles

A profile describes one vendor. `POST /api/settings/provider-profiles` creates one, `PATCH /api/settings/provider-profiles/{profile_id}` modifies one, and `DELETE /api/settings/provider-profiles/{profile_id}` removes one.

Profile fields:

| Field | Description |
|---|---|
| `name` | Display name |
| `provider_type` | `openai_compatible` or `google_gemini` |
| `base_url` | Endpoint address |
| `api_key` | Secret, stored as a secret |
| `capabilities_json` | Capability list |
| `default_models_json` | Default models |
| `config_json` | Extra configuration |
| `enabled` | Enabled state |

Capability values are `text_responses` (OpenAI Responses form text), `image_responses` (OpenAI Responses form image), `image_images` (OpenAI Images form image), and `image_google_gemini` (Google Gemini form image).

The `api_key` is not echoed after save. Leaving the secret field blank during an update does not send the stored value back to the browser. Deleting a profile clears the bindings that reference it, and the resolution layer then returns an explicit configuration error.

### 2.3 Purpose Bindings

`PATCH /api/settings/provider-bindings/{purpose}` selects a profile, model, and request settings for one purpose. The current purpose enumeration is `text` and `image`, and one purpose binds to exactly one provider.

A binding requires the selected profile to advertise the matching capability. When a profile is disabled, the binding is missing, or the model list is empty, the resolution layer returns an explicit configuration error and does not silently fall back to mock.

Implemented providers:

| Category | `provider_kind` |
|---|---|
| Image | `mock`, `openai_responses`, `openai_images`, `google_gemini_image` |
| Text | `mock`, `openai` |

`mock` is a local stub that sends no external request, which makes it suitable for verifying wiring without vendor keys.

### 2.4 Runtime Configuration

`GET /api/settings/runtime` reads the runtime configuration and `PATCH /api/settings` changes it. Runtime settings override the same-named environment variable defaults through the `app_settings` key-value table, with database values taking precedence; deleting an override row returns to the current environment default.

Overridable items cover:

- Allowed image-tool fields and their defaults.
- Maximum generation dimension.
- Upload byte, pixel, and reference-image count limits.
- The generation concurrency ceiling `generation_max_concurrent_tasks` (default 3).
- The image provider call timeout `workflow_image_generation_provider_timeout_seconds` (default 900 seconds).
- The stale threshold and worker failsafe time limit for iterative image sessions.
- Prompt templates.
- Administrator access through `admin_access_required` and business deletion through `deletion_enabled` (off by default, so experience deployments keep products and sessions undeletable to preserve trace evidence).

On first start, `ensure_provider_config_bootstrapped` migrates the legacy `text_*` / `image_*` environment keys into profiles and bindings. The migrated profiles remain editable in the settings page.

### 2.5 Import and Export

`GET /api/settings/export` exports the current configuration format; `POST /api/settings/import/preview` pre-validates an import; `POST /api/settings/import` writes it after the preview passes. A failed import rolls the transaction back, and the configuration stays at its pre-import state.

## 3. Product Creation and Facts

### 3.1 Create a Product

Fill in the form at `/products/new` and submit it; this calls `POST /api/products`. Form fields:

| Field | Required | Description |
|---|---|---|
| `name` | Yes | Product name, at most 255 characters |
| `image` | Yes | Main image file |
| `reference_images` | No | List of reference image files, count bounded |
| `category` | No | Category, at most 120 characters |
| `price` | No | Price |
| `source_note` | No | Product description, at most 4000 characters |
| `canvas_template_key` | No | Canvas template key |
| `template_language` | No | Template language |

A successful creation returns the product detail, including the stored original image and reference images.

### 3.2 Upload Validation

Uploaded content passes validation before it reaches storage; any failed item rejects the upload with the matching status code:

| Check | On failure |
|---|---|
| Declared MIME is in the allowlist | 415 |
| Byte count is within the limit | 413 |
| Content decodes as an image | 400 |
| Real format is in the allowlist | 415 |
| Real format matches the declared `Content-Type` | 400 |
| Pixel count is within the limit | 400 |
| Reference-image count is within the limit | 400 |

Images should be real photos that expose product shape, structure, color, and important details. Logos, certifications, packaging, factory material, and manuals can only be used as evidence when the user actually supplies them.

### 3.3 Canvas Templates

`GET /api/workflow/canvas-templates` lists the available canvas templates. There are 18 built-in templates, covering hero images, Taobao hero images, multiple angles, SKU variants, selling-point infographics, size specifications, scale references, package checklists, usage steps, comparison images, model lifestyle shots, scenes, detail material, campaign promotion, short-video covers, and white-background images.

Creating a product with `canvas_template_key` materializes a legacy DAG workflow from the template; without a template, only the product and its assets are created. The workbench also saves user template groups: `POST /api/products/{product_id}/workflow/user-template-groups` creates one, `PATCH /api/workflow/user-template-groups/{template_id}` renames or adjusts it, and `DELETE /api/workflow/user-template-groups/{template_id}` deletes it.

### 3.4 Reference Images

- `POST /api/products/{product_id}/reference-images` appends reference images and returns the updated product detail.
- `DELETE /api/source-assets/{asset_id}` deletes one reference image. Only source assets of kind `REFERENCE_IMAGE` can be deleted; the main image is unaffected by this endpoint.

### 3.5 Copy

- `PATCH /api/copy-sets/{copy_set_id}` edits copy content.
- `POST /api/copy-sets/{copy_set_id}/confirm` confirms the copy and advances its state from draft to confirmed.

### 3.6 History and Downloads

- `GET /api/products/{product_id}/history` reads the product's history.
- `GET /api/products` lists products with state filtering and `page` / `page_size` pagination (page size 1–100, default 20).
- `GET /api/products/{product_id}` reads the product detail.

Download endpoints locate storage paths by asset and never accept arbitrary file paths:

| Endpoint | Description |
|---|---|
| `GET /api/source-assets/{asset_id}/download` | Download a source asset |
| `GET /api/posters/{poster_id}/download` | Download a poster rendition |

Both accept a `variant` query parameter with the values `original`, `preview`, and `thumbnail`; a missing file returns 404.

### 3.7 Delete a Product

`DELETE /api/products/{product_id}` deletes a product, subject to the site deletion switch `require_deletion_enabled` and current business restrictions. When the switch is off, the endpoint performs no deletion.

## 4. Iterative Image Sessions

The iterative image page is `/image-chat`, covering 13 endpoints.

### 4.1 Session Management

| Action | Endpoint |
|---|---|
| List sessions | `GET /api/image-sessions` |
| Create a session | `POST /api/image-sessions` (optional `title`) |
| Read a session | `GET /api/image-sessions/{image_session_id}` |
| Rename | `PATCH /api/image-sessions/{image_session_id}` (`title` required) |
| Delete a session | `DELETE /api/image-sessions/{image_session_id}` |
| Query progress | `GET /api/image-sessions/{image_session_id}/status` |

### 4.2 Reference Images

- `POST /api/image-sessions/{image_session_id}/reference-images` appends context references.
- `DELETE /api/image-sessions/{image_session_id}/reference-images/{asset_id}` removes one reference.

### 4.3 Submit a Round

`POST /api/image-sessions/{image_session_id}/generate` submits a round. Request fields:

| Field | Default and constraint |
|---|---|
| `prompt` | Required, non-empty, bounded by the runtime limit |
| `size` | Default `1024x1024`, must be a supported size |
| `base_asset_id` | Optional branch base |
| `selected_reference_asset_ids` | Optional, at most 6 |
| `generation_count` | 1–10, default 1 |
| `tool_options` | Optional advanced parameters |

`tool_options` accepts `model`, `quality` (`auto` / `low` / `medium` / `high`), `output_format` (`png` / `jpeg` / `webp`), `output_compression` (0–100), `background`, `moderation`, `action` (`auto` / `generate` / `edit`), `input_fidelity` (`low` / `high`), `partial_images` (0–3), and `n` (1–10).

Submission returns 202 and the task enters `queued`. A session has at most one active execution at a time.

### 4.4 Task Control

- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/retry` retries a task. Only failures with `is_retryable` set can be retried.
- `POST /api/image-sessions/{image_session_id}/generation-tasks/{task_id}/cancel` cancels a task.

The business authority for a task is the durable row in PostgreSQL. Dramatiq carries delivery attempts only; after a worker crash or a lost envelope, the recovery scan rebuilds the delivery from the task row in the database.

### 4.5 Candidates

- `POST /api/image-sessions/{image_session_id}/assets/{asset_id}/attach-to-product` moves a candidate into a product's image library.
- `GET /api/image-session-assets/{asset_id}/download` downloads a candidate and accepts the `variant` parameter.

### 4.6 Failure Messages

Provider errors are classified into 9 categories: `rate_limit`, `quota`, `content_policy`, `connection`, `timeout`, `provider_5xx`, `unsupported_parameters`, `bad_request`, and `unknown`. Each carries a `retryable` flag and a `retry_hint` (`retry_later` / `revise_input` / `check_settings`), pointing at one of three handling directions: retry later, revise the input, or check the settings. Failure reasons pass through redaction before they are written; API keys, tokens, authorization headers, base URLs, prompts, URLs, temporary paths, and stack traces are all filtered.

## 5. Legacy DAG Workflow Graph

The legacy workflow is the reference implementation kept until schema-v3 lands. It covers 19 endpoints, with node types `product_context`, `reference_image`, `copy_generation`, and `image_generation`.

### 5.1 Reading

- `GET /api/products/{product_id}/workflow` reads the workflow's nodes, edges, and run records.
- `GET /api/products/{product_id}/workflow/status` reads the workflow state summary.

### 5.2 Editing Nodes and Edges

| Action | Endpoint |
|---|---|
| Create a node | `POST /api/products/{product_id}/workflow/nodes` |
| Build a group from a template | `POST /api/products/{product_id}/workflow/template-groups` |
| Duplicate a node group | `POST /api/products/{product_id}/workflow/node-groups/duplicate` |
| Change node configuration | `PATCH /api/workflow-nodes/{node_id}` |
| Copy a node | `PATCH /api/workflow-nodes/{node_id}/copy` |
| Generate an image for a node | `POST /api/workflow-nodes/{node_id}/image` |
| Change a node's image source | `POST /api/workflow-nodes/{node_id}/image-source` |
| Connect nodes | `POST /api/products/{product_id}/workflow/edges` |
| Delete an edge | `DELETE /api/workflow-edges/{edge_id}` |
| Delete a node | `DELETE /api/workflow-nodes/{node_id}` |

A node has at most one active execution at a time, guaranteed by a partial unique index in the database.

### 5.3 Runs

- `POST /api/products/{product_id}/workflow/run` starts a run, with an optional `start_node_id`.
- `POST /api/products/{product_id}/workflow/runs/{run_id}/cancel` cancels a run.
- `POST /api/products/{product_id}/workflow/runs/{run_id}/retry` retries a run. Only runs that failed with `is_retryable` set can be retried.

Run records live in `workflow_runs` (`status`, `failure_reason`, `is_retryable`, `progress_metadata`) and `workflow_node_runs` (`output_json`, `failure_reason`, `copy_set_id`, `poster_variant_id`). The generation admission ceiling is `generation_max_concurrent_tasks`, default 3.

When the queue is unavailable the endpoint returns `QUEUE_UNAVAILABLE_DETAIL`, and the task row stays `queued` for the recovery scan.

## 6. Gallery

- `GET /api/gallery` lists gallery entries.
- `POST /api/gallery` saves an entry; the request body carries `image_session_asset_id` and files one iterative-image candidate into the gallery.

Saving the same candidate again returns 200 with the existing entry; the first save returns 201.

## 7. Generation Queue Overview

`GET /api/generation-queue` summarizes queued and running occupancy for workflows and iterative image generation, which shows queue depth and whether the generation concurrency ceiling has been reached.

## 8. Migrating: the following pages are currently unavailable

The frontend pages below are in place (adopted from the Go branch with zero changes), and they depend on routes the Python backend provides in later phases. Opening them today yields an unauthorized response or a missing route.

| Page | Dependent routes | Landing phase |
|---|---|---|
| Product workbench canvas `/products/:productId` | `/api/v2`, `/api/v3` | P2 |
| Global media library `/media-library` | `/api/media-library` | P3 |
| Agent Dock | `/api/internal/v1/*` (56 routes) | P4 |
| Operator console `/ops`, `/ops/merchants/:merchantId`, `/ops/merchants/:merchantId/products/:productId` | `/api/ops` (13 routes) | P5 |
| Account settings `/account` | `/api/account` (7 routes) | P1 |
| Public email recovery `/password-recovery` | registration and recovery routes under `/api/auth` | P1 |

The phase breakdown lives in [`PYTHON_MIGRATION_PLAN.md`](PYTHON_MIGRATION_PLAN.md). Current implementation facts live in [`ARCHITECTURE.md`](ARCHITECTURE.md).

## 9. Troubleshooting

### Pages Still Redirect to Login After Signing In

Confirm that `ADMIN_ACCESS_KEY` matches the deployment configuration, that the browser is not blocking the `session` cookie, and that `admin_access_required` is in the expected state. `GET /api/auth/session` reports the current session state directly.

### The Settings Page Reports Not Unlocked

When `GET /api/settings/lock-state` returns `configured` as false, the deployment has no `SETTINGS_ACCESS_TOKEN` and the deployer must supply one. When `configured` is true and `unlocked` is false, submit the correct token to `POST /api/settings/unlock`.

### Image Generation Failed

Check the binding for the matching purpose, whether the profile is enabled, and whether the model list is empty. The resolution layer returns an explicit error when a profile is disabled, the binding is missing, or the model is empty, and it does not silently use mock. Error categories and messages are described in 4.6.

### Image Tasks Stay Queued

`GET /api/generation-queue` shows queued and running occupancy. The whole-library generation admission ceiling is `generation_max_concurrent_tasks`, default 3. Confirm Redis is reachable; when the queue is unavailable the endpoint returns `QUEUE_UNAVAILABLE_DETAIL`, the task row stays `queued`, and the recovery scan re-enqueues it.

### An Upload Was Rejected

Use the validation table in 3.2 to identify which item failed: the MIME allowlist, the byte limit, decodability, the real format, format consistency, the pixel limit, or the reference-image count limit.

### A Download Returns 404

Confirm the asset exists and that the `variant` value is correct. `variant` accepts `original`, `preview`, and `thumbnail`; a missing variant file returns 404 as well.

### A Reference Image Cannot Be Deleted

`DELETE /api/source-assets/{asset_id}` accepts only source assets of kind `REFERENCE_IMAGE`. The main image is handled through the product deletion endpoint.

### Do Logs Store Complete Secrets

Application logs do not record API keys, session tokens, complete upload bytes, or data URLs. Treat any log containing a secret as a security issue.

For self-hosted troubleshooting, read `storage-dev/logs/` (Compose: `logs/` under the mounted storage volume). Each line is one readable record with a timestamp, a level, a logger name, and context fields such as `request_id`, `workflow_run_id`, `workflow_node_run_id`, and `image_session_generation_task_id`.

## 10. Synchronization Arrangement for In-Product Help

The in-product projection in `HelpPage.tsx` will be synced with this file in P6.
