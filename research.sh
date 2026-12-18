#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
export PYTHONDONTWRITEBYTECODE=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
case "${1:-open}" in
    restart) exec .venv/bin/python manage.py restart --open --port "${CVR_PORT:-18766}";;
    open) exec .venv/bin/python manage.py start --open --port "${CVR_PORT:-18766}";;
    doctor) shift; exec .venv/bin/python -m backend.lab_doctor "$@";;
    demo) exec .venv/bin/python -m examples.research.demo;;
    preview) exec .venv/bin/python -m backend.lab_preview;;
    import) shift; exec .venv/bin/python -m backend.lab_import "$@";;
    collect) shift; exec .venv/bin/python -m backend.lab_inbox "$@";;
    replay) shift; exec .venv/bin/python -m backend.lab_replay "$@";;
    environment) shift; exec .venv/bin/python -m backend.lab_environment "$@";;
    worker) shift; exec .venv/bin/python -m backend.lab_worker "$@";;
    *) echo '사용법 · ./research.sh open | restart | doctor [--smoke] | demo | preview | import | collect | replay | environment | worker' >&2; exit 2;;
esac
