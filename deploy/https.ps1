# Windows 构建、签发并校验 GeekForge 局域网测试证书。仅在受控开发机运行。
param([string]$SshTarget, [string]$IdentityFile, [switch]$Renew, [switch]$AudioDebug)
$ErrorActionPreference = 'Stop'
if ($SshTarget -notmatch '^geekforge@([0-9.]+)$') { throw 'Use geekforge@IPv4' }
$ip = [ipaddress]::Parse($Matches[1]).IPAddressToString
$keyArgs = @()
if (Test-Path $IdentityFile) { $keyArgs = @('-i', $IdentityFile) }
$ssl = "$env:ProgramFiles/Git/usr/bin/openssl.exe"
if (!(Test-Path $ssl)) { $ssl = (Get-Command openssl.exe).Source }
$ca = "$env:LOCALAPPDATA/GeekForge/TestCA"
$device = "$ca/$ip"

# 外部进程失败立即停止。
function Assert-Step {
    if ($LASTEXITCODE -ne 0) { throw "Deployment failed ($LASTEXITCODE)" }
}

# ==================== 构建与证书 ====================
Push-Location "$PSScriptRoot/.."
try {
    Get-Command ssh.exe,scp.exe,tar.exe,npm.cmd | Out-Null
    ssh.exe @keyArgs -o BatchMode=yes $SshTarget 'uname -m; test -d GeekForge_Media/src'
    Assert-Step
    if (!(Test-Path frontend/node_modules)) {
        npm.cmd --prefix frontend ci
        Assert-Step
    }
    npm.cmd --prefix frontend run build
    Assert-Step
    New-Item -ItemType Directory -Path $ca -Force | Out-Null
    $userSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    icacls.exe $ca /inheritance:r /grant:r "*${userSid}:(OI)(CI)F" | Out-Null
    Assert-Step
    New-Item -ItemType Directory -Path $device -Force | Out-Null
    if (!(Test-Path "$ca/root.crt")) {
        if (Test-Path "$ca/root.key") { throw 'Restore CA certificate first' }
        @("[req]","distinguished_name=dn","[dn]") | Set-Content "$ca/root.cnf" -Encoding ASCII
        & $ssl req -config "$ca/root.cnf" -x509 -newkey rsa:3072 -nodes -days 3650 -sha256 -subj '/CN=GeekForge Test CA' `
            -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' -addext 'keyUsage=critical,keyCertSign,cRLSign' `
            -keyout "$ca/root.key" -out "$ca/root.crt"
        Assert-Step
    }
    & $ssl verify -check_ss_sig -CAfile "$ca/root.crt" "$ca/root.crt"
    Assert-Step
    $publicKey = & $ssl pkey -in "$ca/root.key" -pubout
    Assert-Step
    $certKey = & $ssl x509 -in "$ca/root.crt" -pubkey -noout
    Assert-Step
    if (Compare-Object $publicKey $certKey) { throw 'CA key mismatch' }
    $root = New-Object Security.Cryptography.X509Certificates.X509Certificate2("$ca/root.crt")
    if ($root.Subject -ne 'CN=GeekForge Test CA' -or !$root.Extensions['2.5.29.19'].CertificateAuthority) {
        throw 'Unexpected CA'
    }
    & $ssl x509 -in "$ca/root.crt" -noout -subject -dates -fingerprint -sha256
    Assert-Step
    $root.Thumbprint
    if (!(Test-Path "Cert:/CurrentUser/Root/$($root.Thumbprint)")) {
        Import-Certificate -FilePath "$ca/root.crt" -CertStoreLocation Cert:/CurrentUser/Root | Out-Null
    }
    if (!(Test-Path "Cert:/CurrentUser/Root/$($root.Thumbprint)")) { throw 'CA import failed' }
    if (Test-Path "$device/server.crt") {
        & $ssl x509 -in "$device/server.crt" -checkend 2592000 -noout
        if ($LASTEXITCODE) { $Renew = $true }
    }
    if ($Renew -or !(Test-Path "$device/server.crt")) {
        @("subjectAltName=IP:$ip,IP:10.1.1.1", 'basicConstraints=critical,CA:FALSE',
          'keyUsage=critical,digitalSignature,keyEncipherment','extendedKeyUsage=serverAuth') |
            Set-Content "$device/san.cnf" -Encoding ASCII
        & $ssl req -new -newkey rsa:2048 -nodes -subj "/CN=$ip" -keyout "$device/server.key" `
            -out "$device/server.csr"
        Assert-Step
        & $ssl x509 -req -in "$device/server.csr" -CA "$ca/root.crt" -CAkey "$ca/root.key" `
            -CAcreateserial -days 365 -sha256 -extfile "$device/san.cnf" -out "$device/server.crt"
        Assert-Step
    }
    foreach ($address in @($ip, '10.1.1.1')) {
        & $ssl verify -purpose sslserver -verify_ip $address -CAfile "$ca/root.crt" "$device/server.crt"
        Assert-Step
    }
    & $ssl x509 -in "$device/server.crt" -noout -dates -fingerprint -sha256
    Assert-Step

    # ==================== 只上传运行文件与设备证书 ====================
    $stage = ssh.exe @keyArgs $SshTarget 'umask 077; mktemp -d /home/geekforge/.web-XXXXXXXX'
    Assert-Step
    if ($stage -notmatch '^/home/geekforge/\.web-[a-zA-Z0-9]+$') { throw 'Invalid stage' }
    $files = Get-ChildItem backend/*.py -Exclude test_* | ForEach-Object { "backend/$($_.Name)" }
    tar.exe -czf "$device/web.tgz" frontend/dist backend/config/drive.ini backend/config/media.ini `
        backend/requirements.txt @files deploy/install.sh
    Assert-Step
    scp.exe @keyArgs -q "$ca/root.crt" "$device/web.tgz" "$device/server.key" "$device/server.crt" `
        ../GeekForge_Media/src/audio.cpp "${SshTarget}:$stage/"
    Assert-Step
    $debugMode = 0
    if ($AudioDebug) { $debugMode = 1 }
    ssh.exe @keyArgs -tt $SshTarget "set -e; cd $stage; tar xzf web.tgz; sed -i 's/\r$//' deploy/install.sh; bash deploy/install.sh $ip $debugMode"
    Assert-Step
    Invoke-RestMethod "https://$ip/api/health"
    Invoke-RestMethod "http://${ip}:8000/api/health"
} finally {
    Pop-Location
}
