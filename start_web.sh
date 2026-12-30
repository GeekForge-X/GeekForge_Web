#!/usr/bin/env bash
set -e
# 放在 GeekForge_Web 根目录，使用项目虚拟环境。
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
source .venv/bin/activate
exec python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000
