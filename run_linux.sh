#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Автонастройка окружения
bash ./setup_linux.sh

# На Linux-сервере обычно headless
export PARSER_HEADLESS=1

source .venv/bin/activate
python - <<'PY'
import shutil, sys
bins = ["google-chrome", "google-chrome-stable", "chromium", "chromium-browser"]
found = [b for b in bins if shutil.which(b)]
if not found:
    print("[run][ERROR] Chrome/Chromium not found in PATH after setup.")
    sys.exit(1)
print(f"[run] Browser binaries available: {found}")
PY

python news_parser.py
