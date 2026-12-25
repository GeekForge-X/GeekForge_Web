# GeekForge 测试部署。默认仅上传，-Https 同步配置证书与服务。
param([string]$SshTarget = 'geekforge@192.168.31.47', [switch]$Https, [switch]$Renew,
      [switch]$AudioDebug, [string]$IdentityFile = "$HOME/.ssh/geekforge_rk3566_ed25519")
$ErrorActionPreference = 'Stop'

# HTTPS 模式先暂存、备份，再安装。保留原来的仅上传入口。
if ($Https) {
    & "$PSScriptRoot/deploy/https.ps1" -SshTarget $SshTarget -IdentityFile $IdentityFile `
        -Renew:$Renew -AudioDebug:$AudioDebug
    return
}

# ==================== 部署配置 ====================
$remoteRoot = '/home/geekforge/GeekForge_Web'
$remoteConfig = "$remoteRoot/backend/config"
# 显式列出运行依赖，避免递归上传测试、缓存、开发文档和虚拟环境。
$backendFiles = @(
    'backend/main.py'
    'backend/media.py'
    'backend/config.py'
    'backend/chassis.py'
    'backend/device.py'
    'backend/hub.py'
    'backend/system.py'
    'backend/requirements.txt'
)

# 外部命令失败不会自动触发 PowerShell 异常，必须立即检查退出码。
function Assert-DeploymentStep([string]$StepName) {
    if ($LASTEXITCODE -ne 0) {
        throw "$StepName 失败，退出码 $LASTEXITCODE。部署已停止。"
    }
}

# ==================== 构建与上传 ====================
Push-Location -LiteralPath $PSScriptRoot
try {
    Write-Host '正在构建 Vue 前端…'
    npm.cmd --prefix frontend run build
    Assert-DeploymentStep '前端构建'
    $initialFiles = @('frontend/dist/index.html', 'backend/config/drive.ini', 'backend/config/media.ini')
    foreach ($file in $backendFiles + $initialFiles) {
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) {
            throw "缺少部署文件 $file。部署已停止。"
        }
    }

    Write-Host '正在准备远程目录…'
    # 两份配置分别检查，升级已有部署时只补充缺少的文件。
    $prepareRemote = "set -e; mkdir -p '$remoteRoot/frontend' '$remoteConfig'; " +
        "if [ -e '$remoteConfig/drive.ini' ]; then echo config_exists; fi; " +
        "if [ -e '$remoteConfig/media.ini' ]; then echo media_exists; fi"
    $remoteOutput = ssh.exe $sshTarget $prepareRemote
    Assert-DeploymentStep '创建远程目录'

    Write-Host '正在上传前端 dist…'
    scp.exe -r frontend/dist "${sshTarget}:$remoteRoot/frontend/"
    Assert-DeploymentStep '上传前端'

    Write-Host '正在上传后端运行文件…'
    scp.exe @backendFiles "${sshTarget}:$remoteRoot/backend/"
    Assert-DeploymentStep '上传后端'

    if ($remoteOutput -contains 'config_exists') {
        Write-Host '保留开发板已有的 drive.ini。'
    } else {
        scp.exe backend/config/drive.ini "${sshTarget}:$remoteConfig/"
        Assert-DeploymentStep '上传初始驾驶参数'
    }
    if ($remoteOutput -notcontains 'media_exists') {
        scp.exe backend/config/media.ini "${sshTarget}:$remoteConfig/"
        Assert-DeploymentStep '上传初始媒体参数'
    }
    Write-Host "上传完成 $sshTarget $remoteRoot。未操作远程服务。"
} finally {
    Pop-Location
}
