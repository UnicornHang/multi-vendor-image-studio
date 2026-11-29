#!/usr/bin/env bash
set -euo pipefail
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
cd "$repo_root"
if [[ -f "$repo_root/.env.dev" ]]; then
  set -a
  . "$repo_root/.env.dev"
  set +a
fi

# Resolve a real Python 3.12+ interpreter. Windows exposes a `python3` App Execution Alias stub
# that exits 49 without running anything, so a working interpreter is selected by probing.
resolve_python() {
  local candidate
  for candidate in python3 python; do
    if command -v "$candidate" >/dev/null 2>&1 \
      && "$candidate" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)' >/dev/null 2>&1; then
      printf '%s' "$candidate"
      return 0
    fi
  done
  printf '%s' "python3"
}
PYTHON_BIN="$(resolve_python)"
export PYTHON_BIN

# Prefer the locked backend environment created by `uv sync`. It carries the exact versions
# from backend/uv.lock, which is the only environment the backend test gate is valid in.
if [[ -x "${repo_root}/backend/.venv/bin/python" ]]; then
  BACKEND_PYTHON="${repo_root}/backend/.venv/bin/python"
elif [[ -x "${repo_root}/backend/.venv/Scripts/python.exe" ]]; then
  BACKEND_PYTHON="${repo_root}/backend/.venv/Scripts/python.exe"
else
  BACKEND_PYTHON="$PYTHON_BIN"
fi
export BACKEND_PYTHON

# Local-only defaults keep the API, worker, and Agent service on one authenticated loopback contract.
export AGENT_SERVICE_INTERNAL_TOKEN="${AGENT_SERVICE_INTERNAL_TOKEN:-productflow-local-agent-internal-token-v1}"
export AGENT_SERVICE_BASE_URL="${AGENT_SERVICE_BASE_URL:-http://127.0.0.1:29284}"
export AGENT_LISTEN_ADDRESS="${AGENT_LISTEN_ADDRESS:-127.0.0.1:29284}"
export PRODUCTFLOW_INTERNAL_BASE_URL="${PRODUCTFLOW_INTERNAL_BASE_URL:-http://127.0.0.1:${APP_PORT:-29282}}"

# STORAGE_ROOT is relative to the repo root, not the process cwd.
if [[ -z "${STORAGE_ROOT:-}" ]]; then
  STORAGE_ROOT="./backend/storage-dev"
fi
if [[ "${STORAGE_ROOT}" != /* ]]; then
  STORAGE_ROOT="${repo_root}/${STORAGE_ROOT#./}"
fi
export STORAGE_ROOT
mkdir -p "${STORAGE_ROOT}" "${STORAGE_ROOT}/logs"

# The parent-death signal wrapper is Linux-only: `prctl(PR_SET_PDEATHSIG)` has no counterpart
# elsewhere, and Python's `os.execvp` on Windows does not carry the standard handles over to the
# replaced process, which would swallow the command output.
if [[ "$(uname -s)" == "Linux" ]]; then
  exec "$PYTHON_BIN" "$repo_root/scripts/exec_with_pdeathsig.py" "$@"
fi
exec "$@"
