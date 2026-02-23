#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FRONTEND_DIR="${ROOT_DIR}/frontend"
LIB_ROOT="${FRONTEND_DIR}/.playwright-libs"
LIB_DIR="${LIB_ROOT}/usr/lib/x86_64-linux-gnu"

ensure_playwright_dep() {
  if [[ -f "${LIB_DIR}/libasound.so.2" ]]; then
    return
  fi

  mkdir -p "${LIB_ROOT}"
  local deb_path="/tmp/libasound2t64_playwright.deb"
  local base_url="http://archive.ubuntu.com/ubuntu/pool/main/a/alsa-lib"
  local versions=(
    "1.2.14-1ubuntu1.1"
    "1.2.14-1ubuntu1"
    "1.2.13-1ubuntu0.1"
    "1.2.11-1build2"
  )

  for version in "${versions[@]}"; do
    local url="${base_url}/libasound2t64_${version}_amd64.deb"
    if curl -fsSL -o "${deb_path}" "${url}"; then
      dpkg-deb -x "${deb_path}" "${LIB_ROOT}"
      rm -f "${deb_path}"
      return
    fi
  done

  echo "[playwright-e2e] No se pudo descargar libasound2t64 desde ${base_url}" >&2
  exit 1
}

ensure_playwright_dep

cd "${FRONTEND_DIR}"
export PLAYWRIGHT_SKIP_VALIDATE_HOST_REQUIREMENTS=1
npx playwright install firefox >/dev/null

export LD_LIBRARY_PATH="${LIB_DIR}:${LD_LIBRARY_PATH:-}"

npx playwright test --config=playwright.config.ts --browser=firefox "$@"
