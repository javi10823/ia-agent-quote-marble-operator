#!/usr/bin/env bash
# Reproduce los experimentos de la etapa 1 (sin red, sin modelo, sin gasto). Uso: docs/ndc-oslo/correr.sh [ruta-al-python-del-venv]
# Corre desde cualquier lado; no modifica api/app ni api/tests. Escribe docs/ndc-oslo/experimentos/resultados/*.json
set -euo pipefail
RAIZ="$(cd "$(dirname "$0")/../.." && pwd)"
PY="${1:-$RAIZ/api/venv/bin/python}"
cd "$RAIZ/api"
export DATABASE_URL="sqlite+aiosqlite://" SECRET_KEY=bench-secret-key-0123456789 GOOGLE_DRIVE_FOLDER_ID=bench APP_ENV=test ANTHROPIC_API_KEY=x
"$PY" -m pytest ../docs/ndc-oslo/experimentos -c pytest.ini -p no:cacheprovider -q --rootdir=. -rxX
