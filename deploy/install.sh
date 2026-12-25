#!/usr/bin/env bash
# GeekForge 板端安装。由普通用户从私有暂存目录执行，不改网络和系统音量。
set -Eeuo pipefail
ip=$1
debug=${2:-0}
stage=$PWD
web=$HOME/GeekForge_Web
media=$HOME/GeekForge_Media
site=/etc/nginx/conf.d/geekforge.conf
tls=/etc/nginx/geekforge
units=/etc/systemd/system
backup=$HOME/.geekforge-backups/$(date +%Y%m%d-%H%M%S)
[[ $stage == "$HOME"/.web-???????? && $ip =~ ^[0-9.]+$ && $debug =~ ^[01]$ ]]
[[ $(uname -m) == aarch64 && -r /etc/os-release ]]
grep '^PRETTY_NAME=' /etc/os-release
ip -4 -o addr show | grep -F " $ip/"
test -x "$HOME/ZLMediaKit/MediaServer"
test -f "$media/src/audio.cpp"
test -f frontend/dist/index.html
chmod 600 server.key
trap 'rm -f -- "$stage/server.key"' EXIT
sudo -v
# 仅安装缺失包。已有其他 HTTPS 入口时停止，不接管它。
if ! command -v nginx >/dev/null; then
    if ss -Hlnt "sport = :443" | grep -vF '10.1.1.1:443'; then exit 1; fi
    sudo apt-get install -y --no-install-recommends nginx
    # 仅首次安装时停用软件包附带的欢迎页。
    if [[ $(readlink /etc/nginx/sites-enabled/default) == /etc/nginx/sites-available/default ]]; then
        sudo unlink /etc/nginx/sites-enabled/default
    fi
fi
if ! command -v openssl >/dev/null; then sudo apt-get install -y openssl; fi
if ! command -v cmake >/dev/null; then sudo apt-get install -y cmake; fi
if ! command -v curl >/dev/null; then sudo apt-get install -y curl; fi
openssl x509 -in server.crt -checkip "$ip" -noout
if [[ ! -f $site ]]; then
    if ss -Hlnt "sport = :443 or sport = :8443" | grep -vF '10.1.1.1:443'; then exit 1; fi
elif ! grep -q 'ssl_certificate /etc/nginx/geekforge/server.crt;' "$site"; then
    echo "Unmanaged $site"
    exit 1
fi
if ! systemctl is-active --quiet geekforge-web && ss -Hlnt "sport = :8000" | grep -q .; then
    echo '8000 occupied, stop previous Web first'
    exit 1
fi
if pgrep -x geekforge_media; then echo 'Stop active media first'; exit 1; fi
if [[ -f $units/geekforge-web.service ]] && ! grep -q '^Description=GeekForge Web$' "$units/geekforge-web.service"; then
    echo 'Unmanaged Web unit'
    exit 1
fi
mkdir -p "$web/backend/config" "$web/frontend"
if [[ ! -x $web/.venv/bin/python ]]; then
    sudo apt-get install -y python3-venv
    python3 -m venv "$web/.venv"
fi
if ! "$web/.venv/bin/python" -c 'import fastapi, uvicorn, psutil, websockets' 2>/dev/null; then
    "$web/.venv/bin/pip" install -r backend/requirements.txt
fi
# 从 Web 目标目录的相邻 Bridge 工程安装客户端。
client="$(dirname "$web")/GeekForge_Bridge/gf_client"
if [[ -f "$client/pyproject.toml" ]]; then
    "$web/.venv/bin/python" -m pip install --force-reinstall --no-deps "$client"
elif ! "$web/.venv/bin/python" -c 'from gf_client import GeekForgeClient' 2>/dev/null; then
    echo "请先将 GeekForge_Bridge 放在 $web 的同级目录。" >&2
    exit 1
fi
"$web/.venv/bin/python" -c 'import gf_client, fastapi, uvicorn, psutil, websockets'
# ==================== 备份与恢复 ====================
mkdir -p -m 700 "$backup"
echo "Backup $backup"
cp -a "$web/backend" "$backup/backend"
if [[ -d $web/frontend/dist ]]; then cp -a "$web/frontend/dist" "$backup/dist"; fi
cp -a "$media/src/audio.cpp" "$backup/audio.cpp"
if [[ -x $media/build/geekforge_media ]]; then cp -a "$media/build/geekforge_media" "$backup/"; fi
for file in "$site" "$tls" "$units/geekforge-web.service" "$units/geekforge-zlm.service"; do
    if sudo test -e "$file"; then sudo cp -a "$file" "$backup/"; fi
done

# 用备份替换本次更新的文件，首次安装没有旧服务时保留故障日志。
rollback() {
    trap - ERR
    set +e
    echo "Rolling back $backup"
    cp -a "$backup/backend/." "$web/backend/"
    if [[ -d $backup/dist ]]; then cp -a "$backup/dist/." "$web/frontend/dist/"; fi
    cp -a "$backup/audio.cpp" "$media/src/"
    if [[ -f $backup/geekforge_media ]]; then cp -a "$backup/geekforge_media" "$media/build/"; fi
    if [[ -f $backup/geekforge.conf ]]; then
        sudo cp -a "$backup/geekforge.conf" "$site"
        sudo cp -a "$backup/geekforge/." "$tls/"
    elif [[ -f $site ]]; then
        sudo mv "$site" "$backup/failed.conf"
    fi
    if [[ ! -f $backup/geekforge-zlm.service && -f zlm.service ]]; then
        sudo systemctl disable --now geekforge-zlm
    fi
    if [[ -f $backup/geekforge-web.service ]]; then
        sudo cp -a "$backup/geekforge-web.service" "$units/"
        sudo systemctl daemon-reload
        sudo systemctl restart geekforge-web
    else
        sudo systemctl disable --now geekforge-web
    fi
    sudo nginx -t && sudo systemctl reload nginx
    exit 1
}
trap rollback ERR

# ==================== 媒体和 Web ====================
if ! cmp -s audio.cpp "$media/src/audio.cpp" || [[ ! -x $media/build/geekforge_media ]]; then
    cp audio.cpp "$media/src/"
    cmake -S "$media" -B "$media/build"
    cmake --build "$media/build" --target geekforge_media -j2
fi
# 保留板端既有的 SDP 诊断块，配置只补缺失项。
if [[ -f $web/backend/media.py ]] && grep -q 'TALK SDP DEBUG' "$web/backend/media.py"; then
    python3 - "$web/backend/media.py" <<'PY'
from pathlib import Path
import sys
target = Path('backend/media.py')
marker = '    @router.post("/talk")'
end = '    @router.get("/talk")'
old = Path(sys.argv[1]).read_text()
new = target.read_text()
target.write_text(new[:new.index(marker)] + old[old.index(marker):old.index(end)] + new[new.index(end):])
PY
fi
cp backend/*.py backend/requirements.txt "$web/backend/"
cp -n backend/config/*.ini "$web/backend/config/"
cp -a frontend/dist "$web/frontend/"
if ! pgrep -x MediaServer >/dev/null && ! systemctl is-active --quiet geekforge-zlm; then
    if [[ -f $units/geekforge-zlm.service ]]; then
        grep -q '^Description=GeekForge local ZLMediaKit$' "$units/geekforge-zlm.service"
    fi
    mkdir -p "$HOME/ZLMediaKit/web-log"
    cat > zlm.service <<EOF
[Unit]
Description=GeekForge local ZLMediaKit
After=network.target
[Service]
User=$USER
WorkingDirectory=$HOME/ZLMediaKit
ExecStart=$HOME/ZLMediaKit/MediaServer --log-dir $HOME/ZLMediaKit/web-log
AmbientCapabilities=CAP_NET_BIND_SERVICE
Restart=no
[Install]
WantedBy=multi-user.target
EOF
    sudo install -m644 zlm.service "$units/geekforge-zlm.service"
    sudo systemctl daemon-reload
    sudo systemctl enable --now geekforge-zlm
fi
cat > web.service <<EOF
[Unit]
Description=GeekForge Web
After=network.target gf-agent.service geekforge-zlm.service
[Service]
User=$USER
WorkingDirectory=$web
Environment=GF_AUDIO_DEBUG=$debug
ExecStart=$web/.venv/bin/python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000
Restart=on-failure
[Install]
WantedBy=multi-user.target
EOF
sudo install -m644 web.service "$units/geekforge-web.service"
sudo systemctl daemon-reload
sudo systemctl enable geekforge-web
sudo systemctl restart geekforge-web
curl --noproxy '*' -fsS --retry 25 --retry-connrefused --retry-delay 1 http://127.0.0.1:8000/api/health

# ==================== TLS 与同源代理 ====================
sudo install -d -m700 "$tls"
sudo install -m600 server.key "$tls/server.key"
sudo install -m644 server.crt "$tls/server.crt"
# AP 的 443 由 Cockpit 占用。始终根据连接目的地址选择后端，忽略客户端 Host。
cat > site.conf <<'NGINX'
server {
    listen BOARD_IP:443 ssl;
    listen 0.0.0.0:8443 ssl;
    ssl_certificate /etc/nginx/geekforge/server.crt;
    ssl_certificate_key /etc/nginx/geekforge/server.key;
    ssl_protocols TLSv1.2 TLSv1.3;
    access_log off;
    location / {
        proxy_pass http://$server_addr:8000;
        proxy_set_header Host $server_addr;
        proxy_set_header X-Forwarded-For "";
        proxy_set_header X-Forwarded-Proto "";
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_read_timeout 120s;
    }
}
NGINX
sed -i "s/BOARD_IP/$ip/" site.conf
sudo install -m644 site.conf "$site"
sudo nginx -t
sudo systemctl enable --now nginx
sudo systemctl reload nginx
sleep 1
curl --noproxy '*' --cacert root.crt -fsS "https://$ip/api/health"
sudo systemctl is-active nginx geekforge-web
ss -Hlnt 'sport = :8080' | grep 8080
trap - ERR
cd "$HOME"
rm -rf -- "$stage"
