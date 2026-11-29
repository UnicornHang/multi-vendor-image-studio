set dotenv-load := true

# Business backend is Python (FastAPI + SQLAlchemy + Alembic + Dramatiq).
# Frontend is React/Vite. Agent runtime is Node.js + Pi SDK.

# ---------------------------------------------------------------- backend (Python)

# Apply the Alembic schema. Run before the API and the worker start.
migrate:
    bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m alembic upgrade head'

# Recreate the locked backend environment from backend/uv.lock.
backend-sync:
    bash scripts/with_dev_env.sh bash -c 'cd backend && (command -v uv >/dev/null 2>&1 && uv sync --extra dev || "$BACKEND_PYTHON" -m uv sync --extra dev)'

# Truncate live business rows. Keeps provider_profiles / provider_bindings / app_settings
# (dumped first to storage-dev/settings-keep.sql). Does not drop the schema.
wipe-dev-data:
    bash scripts/with_dev_env.sh bash -c '"$PYTHON_BIN" scripts/wipe_dev_data.py --yes'

seed-dev-providers:
    bash scripts/with_dev_env.sh bash -c '"$PYTHON_BIN" scripts/wipe_dev_data.py --seed-from-env'

# Full backend gate. Packages that need PostgreSQL skip when DATABASE_URL is unset.
api-test:
    bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m pytest -p no:randomly'

# Focused backend run: just api-test-file backend/tests/test_x.py
api-test-file path:
    bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m pytest -p no:randomly {{path}}'

# Opt-in live provider gate. Needs PRODUCTFLOW_RUN_LIVE_PROVIDERS=1 plus real provider keys.
api-test-live-providers:
    PRODUCTFLOW_RUN_LIVE_PROVIDERS=1 bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m pytest -p no:randomly -m live'

api:
    bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m uvicorn productflow_backend.main:app --host 0.0.0.0 --port "${APP_PORT:-29282}"'

worker:
    bash scripts/with_dev_env.sh bash -c 'cd backend && "$BACKEND_PYTHON" -m dramatiq --processes 2 --threads 4 productflow_backend.workers'


# ---------------------------------------------------------------- agent service (Node)

agent-service-install:
    pnpm --dir agent-service install --frozen-lockfile

agent-service-run:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service dev'

agent-service-test:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service test'

agent-service-check-contracts:
    pnpm --dir agent-service run check-contract-artifacts

agent-service-generate-contracts:
    pnpm --dir agent-service run generate-contract-artifacts

# ---------------------------------------------------------------- agent evals (L0-L6)

# Opt-in real-model skill/tool evals. Requires AGENT_PROVIDER_API_KEY.
agent-evals-live:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts run-live --trials 3'

agent-evals-smoke skill:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts run-live --trials 1 --filter "$1"' -- '{{skill}}'

agent-evals-report run:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts report "$1"' -- '{{run}}'

agent-evals-diff baseline candidate:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts diff "$1" "$2"' -- '{{baseline}}' '{{candidate}}'

agent-evals-coverage:
    pnpm --dir agent-service exec tsx evals/cli.ts coverage

agent-evals-freeze-collection plan:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts freeze-collection "$1"' -- '{{plan}}'

agent-evals-run-collection manifest purpose:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts run-collection "$1" --purpose "$2" --trials 3' -- '{{manifest}}' '{{purpose}}'

agent-evals-export-development run manifest:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts export-development "$1" "$2"' -- '{{run}}' '{{manifest}}'

agent-evals-mutate:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts mutate'

agent-evals-sim:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts run-sim --trials 1'

agent-evals-judge run:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts judge "$1"' -- '{{run}}'

agent-evals-export-labels run:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts export-labels "$1"' -- '{{run}}'

agent-evals-import-labels file:
    pnpm --dir agent-service exec tsx evals/cli.ts import-labels "$1"

agent-evals-judge-calibrate human judge:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts judge-calibrate --human "$1" --judge "$2"' -- '{{human}}' '{{judge}}'

agent-evals-adversarial:
    bash scripts/with_dev_env.sh bash -c 'pnpm --dir agent-service exec tsx evals/cli.ts run-adversarial --trials 1'

# ---------------------------------------------------------------- web

web-install:
    pnpm --dir web install

web-dev:
    bash scripts/with_dev_env.sh bash -c 'web_port="${WEB_PORT:-29283}"; api_target="${VITE_DEV_PROXY_TARGET:-http://127.0.0.1:${APP_PORT:-29282}}"; VITE_API_BASE_URL= VITE_DEV_PROXY_TARGET="$api_target" pnpm --dir web dev -- --host 0.0.0.0 --port "$web_port" --strictPort'

web-preview-prod:
    pnpm --dir web preview -- --host 0.0.0.0 --port ${WEB_PORT:-29281} --strictPort

web-build:
    pnpm --dir web build
    bash scripts/with_dev_env.sh bash -c '"$PYTHON_BIN" scripts/check_web_bundle_budget.py'

web-test:
    pnpm --dir web test:run

web-lint:
    pnpm --dir web lint

# ---------------------------------------------------------------- orchestration

[parallel]
[private]
dev-services: api worker agent-service-run web-dev

dev-stop:
    bash scripts/stop_dev_app_processes.sh

dev:
    bash scripts/stop_dev_app_processes.sh
    bash scripts/with_dev_env.sh docker compose up -d --wait productflow-postgres productflow-redis
    just migrate
    just dev-services

staging-up:
    bash scripts/with_dev_env.sh docker compose -p productflow-staging -f docker-compose.yml -f docker-compose.staging.yml up -d --wait

staging-down:
    bash scripts/with_dev_env.sh docker compose -p productflow-staging -f docker-compose.yml -f docker-compose.staging.yml down

# ---------------------------------------------------------------- docs and gates

docs-check:
    bash scripts/with_dev_env.sh bash -c '"$PYTHON_BIN" scripts/check_docs.py'

# Full local gate: docs, backend, web.
gate:
    just docs-check
    just api-test
    just web-test
    just web-lint
    just web-build

# ---------------------------------------------------------------- release

release:
    bash scripts/release.sh

release-dry-run:
    DRY_RUN=1 bash scripts/release.sh

release-build-images:
    bash scripts/release-build-images.sh

release-push-images:
    bash scripts/release-push-images.sh

release-pack:
    bash scripts/release-pack.sh

release-backup:
    bash scripts/release-backup.sh

release-restore:
    bash scripts/release-restore.sh

release-upgrade:
    bash scripts/release-upgrade.sh
