#!/usr/bin/env bash
set -euo pipefail
INSPECTOR_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
exec "$INSPECTOR_ROOT/.venv/bin/python" "$INSPECTOR_ROOT/manage.py" start "$@"
