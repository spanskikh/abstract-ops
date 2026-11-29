#!/usr/bin/env bash
set -euo pipefail

export PAGER=cat
export GIT_PAGER=cat
export GH_PAGER=cat

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_SLUG="$(basename "${REPO_ROOT}" | tr '-' '_')"

cd "${REPO_ROOT}"

if [[ ! -x ".venv/bin/pytest" ]]; then
  echo "[run_integration] Error: .venv/bin/pytest not found in ${REPO_ROOT}" >&2
  exit 1
fi

if [[ -f ".env" ]]; then
  set -a
  # shellcheck disable=SC1091
  source ".env"
  set +a
fi

exec "${SCRIPT_DIR}/run_logged.sh" "integration_${REPO_SLUG}" -- \
  .venv/bin/pytest -v -m integration "$@"
