#!/usr/bin/env bash
# 在当前终端管理本次启动的两个前台程序。
set -eu
root=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)
cd "$root"
zlm="$root/../ZLMediaKit"
python="$root/.venv/bin/python"

# 启动前失败不影响已有服务。
fail() {
    echo "启动失败：$*" >&2
    exit 1
}
for tool in ss pgrep; do
    command -v "$tool" >/dev/null || fail "缺少 $tool"
done
for program in "$python" "$zlm/MediaServer"; do
    [[ -f "$program" && -x "$program" ]] || fail "不存在或不可执行：$program"
done
for file in backend/main.py backend/config/media.ini frontend/dist/index.html "$zlm/config.ini"; do
    [[ -r "$file" ]] || fail "找不到或无法读取 $file"
done
if pgrep -x MediaServer >/dev/null; then
    fail "MediaServer 已在运行，请检查已有服务"
fi

# 使用 Web 已配置的 ZLM HTTP 和 RTSP 端口，避免假定固定安装路径。
ports=$("$python" - <<'PY'
import configparser
from urllib.parse import urlsplit

config = configparser.ConfigParser(interpolation=None)
config.read("backend/config/media.ini", encoding="utf-8")
zlm = config["zlmediakit"]
url = urlsplit(zlm["api_base_url"])
port = url.port or {"http": 80, "https": 443}[url.scheme]
print(port, zlm.getint("rtsp_port"))
PY
) || fail "请检查 media.ini 的 zlmediakit 配置"
read -r http_port rtsp_port <<< "$ports"
for port in 8000 "$http_port" "$rtsp_port"; do
    listeners=$(ss -Hlnpt "sport = :$port") || fail "无法检查端口 $port"
    [[ -z "$listeners" ]] || fail "TCP 端口 $port 已被占用，请检查已有服务"
done

# 仅保存直接子进程 PID，退出时先通知两者再等待退出。
zlm_pid=
web_pid=
cleanup() {
    trap '' INT TERM HUP
    for pid in $web_pid $zlm_pid; do
        kill -TERM "$pid" 2>/dev/null || true
    done
    wait || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM HUP

# 端口必须由本次启动的进程监听。
wait_ready() {
    local pid=$1 name=$2 port=$3
    for ((i=0; i<150; i++)); do
        kill -0 "$pid" 2>/dev/null || fail "$name 已退出，请检查上方日志"
        kill -0 "$zlm_pid" 2>/dev/null || fail "MediaServer 已退出"
        if [[ $(ss -Hlnpt "sport = :$port") == *"pid=$pid,"* ]]; then
            return
        fi
        sleep 0.2
    done
    fail "$name 未在端口 $port 就绪，请检查配置和日志"
}

(cd "$zlm" && exec ./MediaServer --log-dir "$zlm/web-log") &
zlm_pid=$!
wait_ready "$zlm_pid" MediaServer "$http_port"
wait_ready "$zlm_pid" MediaServer "$rtsp_port"
"$python" -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000 &
web_pid=$!
wait_ready "$web_pid" FastAPI 8000

echo "启动成功，板端 http://127.0.0.1:8000/ ，局域网 http://开发板IP:8000/ ，按 Ctrl+C 停止。"
status=0
wait -n -p ended "$zlm_pid" "$web_pid" || status=$?
if [[ $ended == "$web_pid" ]]; then
    web_pid=
    name=FastAPI
else
    zlm_pid=
    name=MediaServer
fi
echo "$name 意外退出（状态码 $status），正在清理本次启动的服务。" >&2
exit 1
