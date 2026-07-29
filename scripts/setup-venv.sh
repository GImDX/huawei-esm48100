#!/usr/bin/env bash
set -euo pipefail

PROJECT_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
VENV_PATH="${PROJECT_ROOT}/.venv"
PYTHON_COMMAND=""
RECREATE=0
RUNTIME_ONLY=0

usage() {
  cat <<'EOF'
Usage: scripts/setup-venv.sh [options]

Options:
  --python PATH   Use a specific Python executable.
  --recreate      Remove and recreate the project .venv.
  --runtime-only  Install runtime dependencies without test tools.
  -h, --help      Show this help.
EOF
}

while (($#)); do
  case "$1" in
    --python)
      [[ $# -ge 2 ]] || {
        echo "--python requires a path" >&2
        exit 2
      }
      PYTHON_COMMAND="$2"
      shift 2
      ;;
    --recreate)
      RECREATE=1
      shift
      ;;
    --runtime-only)
      RUNTIME_ONLY=1
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 2
      ;;
  esac
done

python_is_supported() {
  "$1" -c '
import sys
raise SystemExit(0 if sys.version_info >= (3, 12) else 1)
' >/dev/null 2>&1
}

if [[ -n "${PYTHON_COMMAND}" ]]; then
  [[ -x "${PYTHON_COMMAND}" ]] || {
    echo "Python is not executable: ${PYTHON_COMMAND}" >&2
    exit 1
  }
  python_is_supported "${PYTHON_COMMAND}" || {
    echo "Python 3.12 or newer is required: ${PYTHON_COMMAND}" >&2
    exit 1
  }
else
  for candidate in python3.14 python3.13 python3.12 python3; do
    if command -v "${candidate}" >/dev/null 2>&1 &&
      python_is_supported "$(command -v "${candidate}")"; then
      PYTHON_COMMAND="$(command -v "${candidate}")"
      break
    fi
  done
fi

[[ -n "${PYTHON_COMMAND}" ]] || {
  echo "Python 3.12 or newer was not found. Use --python PATH." >&2
  exit 1
}

venv_is_usable() {
  [[ -x "${VENV_PATH}/bin/python" ]] &&
    "${VENV_PATH}/bin/python" -c '
import sys
raise SystemExit(0 if sys.version_info >= (3, 12) else 1)
' >/dev/null 2>&1
}

if [[ -e "${VENV_PATH}" ]]; then
  if ((RECREATE)); then
    if [[ "${VENV_PATH}" != "${PROJECT_ROOT}/.venv" ]]; then
      echo "Refusing to remove unexpected path: ${VENV_PATH}" >&2
      exit 1
    fi
    echo "Removing existing environment: ${VENV_PATH}"
    rm -rf -- "${VENV_PATH}"
  elif ! venv_is_usable; then
    backup_path="${PROJECT_ROOT}/.venv-stale-$(date +%Y%m%d-%H%M%S)"
    echo "Moving non-portable environment to: ${backup_path}"
    mv -- "${VENV_PATH}" "${backup_path}"
  fi
fi

if [[ ! -e "${VENV_PATH}" ]]; then
  echo "Creating environment: ${VENV_PATH}"
  "${PYTHON_COMMAND}" -m venv "${VENV_PATH}"
fi

venv_is_usable || {
  echo "The virtual environment is not usable: ${VENV_PATH}" >&2
  exit 1
}

VENV_PYTHON="${VENV_PATH}/bin/python"
"${VENV_PYTHON}" -m pip install --upgrade pip

if ((RUNTIME_ONLY)); then
  editable_requirement="."
else
  editable_requirement=".[test]"
fi

"${VENV_PYTHON}" -m pip install --editable "${editable_requirement}"
"${VENV_PYTHON}" -c '
import sys
import huawei_esm48100

print(f"Python: {sys.executable}")
print(f"huawei-esm48100: {huawei_esm48100.__version__}")
'
