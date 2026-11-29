# Security Policy

[中文](SECURITY.md) | [English](SECURITY.en.md)

ProductFlow is a self-hosted project. Deployers are responsible for protecting their administrator key, model API keys, database, Redis, file storage, and reverse-proxy entry point.

The business backend of this repository is **mid-migration**: it moves from Go to Python / FastAPI. This document describes the current Python implementation, and the migration contract lives in [docs/PYTHON_MIGRATION_PLAN.md](docs/PYTHON_MIGRATION_PLAN.md).

## Supported Versions

Security fixes target the latest code on the default branch. The project is at an early stage and does not maintain multiple long-term support versions.

## Reporting a Security Issue

Do not paste real secrets, database URLs, cookies, model API keys, private images, or production logs into a public issue.

If you find a security problem, contact the maintainers through a private channel; prefer the platform's private vulnerability reporting feature when it is available. A report should include:

- Impact and reproduction steps.
- The affected commit or version.
- Whether the relevant configuration uses default values.
- Minimal logs or screenshots, without real secrets.

## Current Security Model

The Python backend currently runs a **single-administrator model**:

- The login entry point is `POST /api/auth/session`, whose body carries `admin_key`, compared against `ADMIN_ACCESS_KEY`.
- The login state is stored in a signed cookie named `session`. Every business endpoint except `/healthz` and FastAPI's own documentation endpoints requires that session; `POST /api/auth/session` is the login entry point itself.
- Configuration management has a separate `SETTINGS_ACCESS_TOKEN` unlock state, obtained through `POST /api/settings/unlock`, which sets an `settings_unlocked` marker in the session. Provider profile import and export require the unlocked state.
- When `ADMIN_ACCESS_REQUIRED=false`, the `require_admin` dependency passes through, and `POST /api/auth/session` marks the caller authenticated directly. That switch suits isolated local environments only.
- `DELETION_ENABLED` controls whether delete endpoints are open; it is disabled by default.

Multi-merchant accounts, member roles, email-code registration and recovery belong to P1. Authentication rate limiting, cross-merchant 404 isolation and operation auditing belong to P1–P5 and are not implemented yet.

## Sessions and Cookies

- The session middleware is built on Starlette's `SessionMiddleware`. The signing key is `SESSION_SECRET` (16 characters minimum), and the signature uses `itsdangerous`'s `TimestampSigner`.
- The cookie name is fixed to `session`, with `SameSite=Lax`. `HttpOnly` comes from the framework default, and `Secure` is controlled by `SESSION_COOKIE_SECURE` (default `false`).
- Production deployments must set `SESSION_COOKIE_SECURE` to `true` and serve the app over HTTPS.
- The cookie is signed rather than encrypted, so clients can read its contents. Only boolean markers such as `is_authenticated` and `settings_unlocked` are stored in it; do not put sensitive data in the session.
- The session middleware uses a process-local monotonic timestamp (`ClockStableSessionMiddleware`), so a wall-clock rollback does not extend the validity of an already signed cookie. That protection does not stay continuous across a process restart.
- State-changing endpoints rely on the cookie session, `SameSite=Lax` and the CORS allowlist for cross-site protection. There is no dedicated CSRF token.

## Provider Secrets

- Provider profiles live in the `provider_profiles` table, where `api_key` is a plaintext `Text` column without envelope encryption. Treat the database file, its backups and any read replica as credential-grade data.
- The profile listing endpoint returns only a `has_api_key` boolean and never echoes the key.
- **The settings export endpoint `GET /api/settings/export` outputs the plaintext `api_key` of every profile.** It requires both an administrator session and the settings unlock state. Treat exported files as credential-grade data, and keep them out of issues, pull requests, documentation and chat logs.
- `SETTINGS_ACCESS_TOKEN` must differ from `ADMIN_ACCESS_KEY`; configuration loading validates this and fails to start when they match.
- Provider API keys belong in private environment variables or on the settings page only.

## Uploads and Media Storage

- Upload endpoints accept only the types in `UPLOAD_ALLOWED_IMAGE_MIME_TYPES`, by default `image/png`, `image/jpeg` and `image/webp`.
- The per-file size limit is `UPLOAD_MAX_IMAGE_BYTES` (10 MiB by default), the pixel limit is `UPLOAD_MAX_PIXELS` (16 million by default), and the reference-image count limit is `UPLOAD_MAX_REFERENCE_IMAGES` (6 by default).
- The server decodes uploads with Pillow, confirms the content is decodable, confirms the detected format is in the allowlist, and confirms the detected format matches the declared `Content-Type`. A mismatch is rejected.
- Storage paths must be relative. `LocalStorage.resolve()` resolves and then verifies that the result is still inside the storage root; absolute paths and out-of-root paths are rejected, which blocks path traversal.
- Files on disk use UUID names; the original filename contributes only its extension and never enters the directory structure.
- Thumbnails and previews are derived with Pillow, written to a temporary file and then atomically replaced, so readers do not observe a half-written image.
- Back up the upload and generated-file directories regularly and apply access control appropriate to the business.

## Network and Reverse Proxy

- `BACKEND_CORS_ORIGINS` is a comma-separated list of exact origins and is used together with `allow_credentials=True`. Fill in the real browser origins in production and never use `*`.
- Redis and PostgreSQL must not be exposed to the public internet. Redis currently carries the Dramatiq queue broker; PostgreSQL holds the authoritative business state.
- The `X-Request-ID` request and response headers are preserved so client requests can be correlated with server logs.
- The Python backend does not read `TRUSTED_PROXY_CIDRS`, `METRICS_BEARER_TOKEN`, `SMTP_*`, `AUTH_RATE_LIMIT_*` or `AGENT_SERVICE_*` today. `.env.example` marks those entries as reserved for the migration, and they have no effect until their stages land.
- `productflow-agent-service` declares the Compose profile `agent` and does not start by default. Before enabling it, confirm that its internal token matches the backend configuration.

## Database and Migrations

- `DATABASE_URL`, `REDIS_URL`, `SESSION_SECRET` and `ADMIN_ACCESS_KEY` are read from environment variables only and are never overridden from the database at runtime.
- Alembic migrations under `backend/alembic/versions/` are the schema authority, currently 29 versions. The production path does not use SQLAlchemy `create_all`.
- Migrations change table structure and constraints. Back up before upgrading, following [release/README.md](release/README.md).

## Logging

- Logs are written under `LOG_DIR`, with `LOG_MAX_BYTES` and `LOG_BACKUP_COUNT` controlling rotation and `LOG_RETENTION_DAYS` controlling retention. The application removes expired logs at startup.
- Logs may contain product titles, prompts, provider response summaries and file paths. Do not expose the log directory to unauthenticated readers in production.

## Deployer Security Checklist

- Replace `ADMIN_ACCESS_KEY`, `SESSION_SECRET` and `POSTGRES_PASSWORD`; never keep the example placeholders. Set `SETTINGS_ACCESS_TOKEN` to a separate random value.
- Set `SESSION_COOKIE_SECURE=true` in production and enable HTTPS at the reverse proxy.
- Configure `BACKEND_CORS_ORIGINS` correctly and allow only trusted origins to reach the backend.
- Do not commit `.env`, `web/.env`, storage, logs, settings export files or database dumps.
- Restrict access to the database and storage directories. Handle settings export files as credentials and set a retention period for them.
- Rotate `ADMIN_ACCESS_KEY`, `SESSION_SECRET` and provider API keys on a regular schedule.

## Known Boundaries

The capabilities below are not implemented yet, and deployers have to cover them at the gateway and operations layers:

- Authentication rate limiting. The login and settings-unlock endpoints have no rate limit, and the `ADMIN_ACCESS_KEY` comparison is a plain string comparison.
- Multi-user and permission models. There is a single shared administrator key, with no accounts, roles or object-level access control.
- Email-code registration, password recovery and login notifications (P1).
- Audit logging and operation tracing (P1–P5).
- Encrypted storage and rotation of provider secrets (planned from P1).
- FastAPI's built-in `/docs`, `/redoc` and `/openapi.json` are open to every visitor by default. Production deployments should restrict those paths at the reverse proxy or disable them in the application.
- The current build should not be exposed directly as a public multi-user service.
