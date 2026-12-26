# GeekForge Web

在 RK3566 上运行的机器人控制台。浏览器通过 FastAPI 查看系统与设备状态、操作设备、播放音视频和显示视觉结果。仓库已包含编译好的网页，普通安装无需 Node.js 或 npm。

## 运行条件

推荐 Ubuntu 22.04 ARM64、Python 3.10 以上版本。请使用普通用户安装，在可信局域网内访问。控制接口连接真实硬件，客户端标识不提供身份认证，请勿直接暴露到公网。

- **网页和系统状态**需要 Web 仓库及 Bridge 提供的 `gf_client`。即使未连接 ESP32-S3，也可以启动网页、检查服务和查看板端系统状态。
- **设备反馈与控制**需要同一台板上的 `gf-agent`、串口和匹配的 ESP32-S3 固件。先按 Bridge 的 README 安装服务，重新登录后运行 `gf info`。
- **音视频和视觉**需要独立安装的 ZLMediaKit、编译好的 GeekForge Media、摄像头及音频设备。视觉功能另需 RKNN Runtime、RGA 和模型。Web 按需启动采集程序，不要同时手动推流。

## 快速安装

示例使用主目录。三个仓库也可以放在其他同一父目录下。私有仓库需要访问权限。已有的仓库无需重复下载。

```bash
sudo apt update
sudo apt install -y git python3 python3-venv
cd "$HOME"
git clone https://github.com/GeekForge-X/GeekForge_Bridge.git
git clone https://github.com/GeekForge-X/GeekForge_Web.git
cd GeekForge_Web
./install.sh
```

若还需要视频，请继续按 GeekForge Media 仓库的说明安装。安装器检查 `frontend/dist/`，创建或复用根目录的 `.venv`，安装 Python 依赖和相邻的 `GeekForge_Bridge/gf_client`。不会重编前端、改写用户配置或注册系统服务。解压下载包后请核对目录名。若执行权限丢失，可用 `bash install.sh`。Bridge 位于其他位置时可指定 `GF_CLIENT_DIR`。

```bash
GF_CLIENT_DIR="$HOME/GeekForge_Bridge/gf_client" ./install.sh
```

## 启动服务

### 一键启动（首次部署完成后）

推荐将 `GeekForge_Web/`、`GeekForge_Bridge/`、`GeekForge_Media/` 和 `ZLMediaKit/` 放在同一父目录。请先完成上面的安装，并准备好相邻的 `ZLMediaKit/MediaServer` 和 `config.ini`，核对下方音视频配置。脚本使用 Ubuntu 22.04 的 Bash、`ss`、`pgrep` 和 Web 的 `.venv/bin/python`，不会自动安装依赖或构建网页。

**本次安全锁和 HUD 更新需要重新构建网页**。仓库中的预编译页面可能早于源码。可在有兼容 Node.js 和 npm 的开发机上进入 Web 工程执行以下命令，将生成的完整 `frontend/dist/` 同步到板端同一位置。仅使用已有静态资源的板端无需 Node.js。

```bash
cd frontend
npm ci
npm run build
cd ..
```

若已配置 systemd，先用 `systemctl is-active geekforge-zlm geekforge-web` 检查状态，避免重复启动。常规启动只需执行以下命令。若执行权限丢失，在工程目录运行 `chmod +x start.sh`。

```bash
cd ~/GeekForge_Web
./start.sh
```

脚本先在 ZLMediaKit 目录启动 MediaServer（日志目录为 `web-log`），再启动单进程 FastAPI。两者共用当前终端，启动成功后访问 `http://开发板IP:8000/`。遇到端口占用时用 `ss -lntp` 检查 8000 和 `backend/config/media.ini` 中的 ZLM HTTP、RTSP 端口，确认与 ZLM 配置一致。已有实例或仅使用设备页面时，按以下分步方式启动所需程序。

### 1. 使用音视频时，先启动 ZLMediaKit

如仅使用设备和系统页面，可跳至第 2 步。按 [GeekForge Media](https://github.com/GeekForge-X/GeekForge_Media) 说明获取源码并构建程序。核对 `backend/config/media.ini` 的 `executable`、摄像头、音频设备、模型和标签绝对路径，以及 ZLM 的 `config_path`、API 地址和 RTSP 端口。示例安装目录为 `$HOME/GeekForge_Media`，换账户或目录时要相应调整。

部署脚本约定 ZLMediaKit 位于 `$HOME/ZLMediaKit`。先检查是否已有服务或进程。

```bash
systemctl is-active geekforge-zlm
pgrep -x MediaServer
```

若已运行，请复用该实例。否则在第一个终端启动，安装目录不同时替换下方路径。

```bash
cd "$HOME/ZLMediaKit"
ls -l MediaServer config.ini
./MediaServer
```

是否需要提权取决于监听端口和进程权限。默认 RTSP 端口为 554。已有部署服务可通过 `CAP_NET_BIND_SERVICE` 绑定低端口。如果普通用户启动明确报低端口权限不足，确认程序来源可信后，可在该目录改用 `sudo ./MediaServer`。不要启动多个实例。ZLM 认证值由运行配置或环境变量 `GF_ZLM_SECRET` 提供，勿写入仓库。

### 2. 启动 Web 后端

在另一个终端执行。若已运行 `geekforge-web` 系统服务，请先确认端口占用，避免重复启动。

```bash
cd "$HOME/GeekForge_Web"
source .venv/bin/activate
python -m uvicorn main:app --app-dir backend --host 0.0.0.0 --port 8000 --workers 1
```

保持单进程，设备会话和媒体状态保存在进程内。FastAPI 启动时将 `frontend/dist/` 挂载到网站根路径。

## 浏览器访问

在板端另一个终端运行以下命令，选择与电脑或手机同一网络的 IPv4 地址。

```bash
hostname -I
python3 -c 'from urllib.request import urlopen; print(urlopen("http://127.0.0.1:8000/api/health").read().decode())'
```

打开 `http://开发板IP:8000/`。健康接口返回 `ok` 表示后端已启动。Web 与 App 共用单客户端连接，先退出其他控制端。网页首次进入、刷新或设备通道重连后默认锁定。点击“姿态回中”旁的锁图标解锁，摇杆回中并松开按键后才能重新操控。上锁会释放本页控制并请求关闭照明、LASER 和 Launcher，不影响音视频及监控。图标仅表示网页输入状态，请查看设备反馈和错误提示，断线时无法保证停止请求送达。

局域网 HTTP 可用于普通访问，传输未加密。麦克风对讲需要浏览器信任的 HTTPS 和麦克风权限，部分浏览器也限制 HTTP 下的手柄访问。如已有 HTTPS 反向代理，将根路径代理到 8000，并允许 `/ws/device`、`/ws/system` 的 WebSocket 升级。已有配套 nginx 部署可按证书和监听配置访问 HTTPS 443 或 8443。`./install.sh` 不配置 HTTPS。

## 停止与更新

先在页面停止音视频并断开连接。一键启动时在当前终端按 Ctrl+C，脚本只清理本次启动的两个进程。`gf-agent` 独立运行，不受脚本管理。分步启动时，在运行 Uvicorn 的终端按 Ctrl+C。若手动启动了 MediaServer 且没有其他用户使用，再在相应终端按 Ctrl+C。系统服务用 systemd 单独管理。

更新前保留 `backend/config/` 下的本机配置。若 Git 提示本地修改冲突，先备份并合并，避免覆盖设备参数。

```bash
cd "$HOME/GeekForge_Web"
git pull --ff-only
./install.sh
```

按上面的命令重新启动后端。Bridge 有更新时也需先在相邻仓库执行 `git pull --ff-only`，再运行 Web 安装脚本刷新客户端。

## 常见问题

- **首页打不开**　先检查 `/api/health`。若健康检查正常而首页返回 404，请确认下载了完整 `frontend/dist/`，恢复文件后重启后端。
- **设备离线**　检查 `systemctl status gf-agent`、`gf info` 和串口连接。未连接下位机时没有真实设备反馈，不能执行设备控制。
- **没有视频**　检查 MediaServer、`backend/config/media.ini`、设备权限及是否有另一个采集进程。Wi-Fi 信号读数缺失时可安装 `iw`。
- **找不到 gf_client**　确认相邻目录名称为 `GeekForge_Bridge`，或使用上面的 `GF_CLIENT_DIR` 示例。

## 二次开发

仅修改前端时需要 Node.js 22.18 以上的 22.x 或 ≥24.12 及配套 npm。从 Web 仓库根目录执行。

```bash
cd frontend
npm ci
npm run build
```

构建会更新首页和 `media-test.html` 两个入口及其资源。发布时将源码与完整 `frontend/dist/` 同步提交，包含旧哈希资源的删除。不提交 `node_modules/`。
