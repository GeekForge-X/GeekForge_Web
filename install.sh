#!/usr/bin/env bash
# 在当前工程内安装 Web，媒体服务和设备服务由用户单独管理。
set -euo pipefail
web=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$web"
parent=$(dirname -- "$web")
client=${GF_CLIENT_DIR:-"$parent/GeekForge_Bridge/gf_client"}

fail() {
    echo "安装失败：$*" >&2
    exit 1
}

[[ $(uname -s) == Linux ]] || fail "请在 Linux 开发板上执行。"
command -v python3 >/dev/null || fail "请先执行 sudo apt install python3 python3-venv"
python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' || fail "需要 Python 3.10 或更高版本。"
[[ -f backend/requirements.txt && -f backend/main.py ]] || fail "Web 后端不完整，请重新获取仓库。"
if [[ ! -f "$client/pyproject.toml" || ! -f "$client/client.py" || ! -f "$client/__init__.py" ]]; then
    echo "未找到完整的 gf_client：$client" >&2
    printf '请在相邻目录安装 Bridge 后重试：\ngit clone https://github.com/GeekForge-X/GeekForge_Bridge.git %q\n' "$parent/GeekForge_Bridge" >&2
    fail "已有其他目录时，执行 GF_CLIENT_DIR=/实际路径/gf_client ./install.sh"
fi

# 两个 Vite 入口都需要对应的带哈希文件名的资源。
python3 - <<'PY'
from pathlib import Path
import re

dist = Path("frontend/dist")
for entry in ("index.html", "media-test.html"):
    page = dist / entry
    if not page.is_file():
        raise SystemExit(f"缺少 {page}，请重新获取完整 frontend/dist。")
    assets = re.findall(r"""(?:src|href)=["']/assets/([^"']+)["']""", page.read_text("utf-8"))
    if not any(name.endswith(".js") for name in assets):
        raise SystemExit(f"{page} 未引用正式 JS 资源，请恢复完整 frontend/dist。")
    for name in assets:
        path = dist / "assets" / name
        if not path.is_file() or not path.stat().st_size:
            raise SystemExit(f"缺少或损坏 {path}，请恢复完整 frontend/dist。")
PY

python="$web/.venv/bin/python"
if [[ ! -e .venv ]]; then
    python3 -c 'import venv, ensurepip' 2>/dev/null || fail "请先执行 sudo apt install python3-venv"
    python3 -m venv .venv
fi
[[ -x "$python" ]] || fail "现有 .venv 不可用，请先检查或另行备份。"
"$python" -c 'import sys, pip; sys.exit(sys.prefix == sys.base_prefix or sys.version_info < (3, 10))' ||
    fail "请检查 .venv 中的 Python 版本和 pip。"
"$python" -m pip install -r backend/requirements.txt
"$python" -m pip install --force-reinstall --no-deps "$client"
"$python" -m pip check
"$python" -c 'from gf_client import GeekForgeClient; import fastapi, uvicorn, psutil, websockets'

# 设备和媒体缺失不影响网页启动。仅检查路径，不改写用户的 INI。
[[ -S /run/geekforge/agent.sock ]] || echo "提示：未检测到默认 Agent Socket，设备控制需启动 gf-agent。"
command -v iw >/dev/null || echo "提示：未安装 iw，Wi-Fi 信号读数可能不可用。"
"$python" - <<'PY'
from configparser import ConfigParser
from pathlib import Path
import os

config = ConfigParser(interpolation=None)
config.read("backend/config/media.ini", encoding="utf-8-sig")
media = Path.cwd().parent / "GeekForge_Media"
for section, key, suggested in [
    ("media", "executable", media / "build/geekforge_media"),
    ("vision", "model_path", media / "models/yolov8/yolov8.rknn"),
    ("vision", "labels_path", media / "models/yolov8/coco_80_labels_list.txt"),
    ("zlmediakit", "config_path", Path.home() / "ZLMediaKit/config.ini"),
]:
    path = Path(config.get(section, key, fallback=""))
    if not path.is_file() or not os.access(path, os.R_OK) or (key == "executable" and not os.access(path, os.X_OK)):
        print(f"提示：请核对 backend/config/media.ini 的 {section}.{key}，常用位置为 {suggested}")
server = Path(config.get("zlmediakit", "config_path", fallback="")).parent / "MediaServer"
if not os.access(server, os.X_OK):
    print("提示：请确认 ZLMediaKit 的安装位置。音视频需要运行 MediaServer。")
PY

printf '\n安装完成。请在终端执行：\ncd %q\n' "$web"
echo 'source .venv/bin/activate'
echo 'python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1'
echo '访问 http://开发板IP:8000/ ，用 hostname -I 查看地址。按 Ctrl+C 停止。'
