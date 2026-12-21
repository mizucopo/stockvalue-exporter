#!/usr/bin/env bash
set -euo pipefail

docker run --rm --network none "${1:?image}" python -c '
import shutil
import sys

print(sys.executable, sys.version)
if sys.prefix != "/app/.venv" or shutil.which("gunicorn") != "/app/.venv/bin/gunicorn":
    sys.exit("Python and Gunicorn must use /app/.venv")
if f"{sys.version_info.major}.{sys.version_info.minor}" != sys.argv[1]:
    sys.exit(f"Expected Python {sys.argv[1]}")
' "$(cat .python-version)"
