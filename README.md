# GeekForge_Web

Vue 控制台与 FastAPI 后端。浏览器通过同源 HTTP 和 WebSocket 读取设备状态，后端连接 Bridge 并按需启动 Media。

## 环境与目录

- `frontend/` 使用 Node.js 22.18 以上的 22.x 或 ≥24.12，配套 npm。`backend/` 建议使用 Linux、Python 3.11 和 venv。
- 在 RK3566 上先安装 GeekForge_Bridge 并确认 `gf info` 可用。Web 运行用户需要 Agent Socket 权限。`deploy/` 提供板端安装和局域网 HTTPS 脚本。
- 音视频需要在同一台板上构建 GeekForge_Media，另行安装并启动一个支持 RTSP 与 WebRTC 的 ZLMediaKit MediaServer。仅在可信隔离网络使用，客户端标识不提供身份验证。

## 构建与启动

以下命令在板端仓库根目录执行。假设 GeekForge_Bridge 检出到 `$HOME/GeekForge`。若使用其他路径，请调整 Client 的安装命令。Client 由 Bridge 提供，未包含在后端 requirements 中。

```bash
cd frontend
npm ci
npm run build
cd ..
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r backend/requirements.txt
python -m pip install "$HOME/GeekForge/gf_client"
python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1
```

也可在开发机完成前端构建并将 `frontend/dist/` 放到板端相同位置。后端启动时挂载该目录。设备会话与媒体状态保存在进程内，保持单进程运行。

在板端另一个终端做只读检查。

```bash
curl -fsS http://127.0.0.1:8000/api/health
curl -fsS http://127.0.0.1:8000/api/config
```

浏览器访问 `http://板端IPv4:8000/`。健康接口返回 `ok` 仅说明服务在线。连接前先退出占用设备的 App，保持控制锁定。

## 媒体与 HTTPS

核对 `backend/config/drive.ini` 的底盘参数和 `backend/config/media.ini` 的可执行程序、摄像头、ALSA 设备、模型、标签与 ZLM 配置文件路径。ZLM 的 HTTP API、RTSP 端口及流名称须与该文件一致。后端从运行配置读取认证值，也支持环境变量 `GF_ZLM_SECRET`，不要将其写入仓库。由 Web 管理采集时先退出独立推流进程。

浏览器麦克风需要受信任的 HTTPS。可使用已有反向代理，将根路径及 WebSocket 一并转发到端口 8000。受控测试环境也可从 Windows PowerShell 使用以下可选脚本。

```powershell
$ip = Read-Host '板端 IPv4'
.\deploy.ps1 -Https -SshTarget "geekforge@$ip"
```

此脚本要求 Windows OpenSSH、tar、OpenSSL、npm 和免交互 SSH 登录。开发机需在相邻目录放置 GeekForge_Media。板端需使用 `geekforge` 账户、sudo、`$HOME/GeekForge_Media` 和 `$HOME/ZLMediaKit/MediaServer`。脚本会签发测试证书、向当前用户证书库添加信任、更新板端服务和 nginx，必要时重编媒体主程序。请先核对目标和已有服务，勿与手动 Uvicorn 实例并行。

设备状态和系统监控分别使用 `/ws/device` 与 `/ws/system`。配置反向代理时，确保这两个路径支持 WebSocket 升级。使用 GeekForge_App 时填写同一台板的地址和后端端口。

## 仓库地址

预定地址（尚未创建） [GeekForge-X/GeekForge_Web](https://github.com/GeekForge-X/GeekForge_Web)
