"""一次性生成「本机模型连接器」——让云端页面用上本机 Ollama 的最后一块拼图。

为什么不用浏览器中继就够
------------------------
Chrome/Edge 从 2025 年起限制公开网页访问本机网络（LNA）。云端页面即使拿到用户点
「允许」，在多数版本里仍然连不上 127.0.0.1；即便通了，还要再改 OLLAMA_ORIGINS 放行
跨域。两条限制叠在一起，普通用户基本走不完。

连接器换了个方向：**本机进程主动连云端**（出站长轮询，属于普通 HTTPS 访问，不会被
任何策略拦），有活就调本机 http://127.0.0.1:11434，再把结果回传。浏览器完全不参与，
所以 LNA / CORS / 系统代理都不再是问题。

为什么不直接发一个 .exe
----------------------
发 .ps1 或 .py 都要额外装东西；.cmd + 内嵌 PowerShell 是 Windows 自带的零依赖方案。
脚本躺在同一个文件里（`#@PS` 之后），由 .cmd 自己读出来执行，用户只需下载并双击一个文件。
"""
import base64
import re

SAFE_CODE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
SAFE_ORIGIN = re.compile(r"^https?://[A-Za-z0-9.\-:]+$")

SCRIPT = r"""#@PS
$ErrorActionPreference = 'Continue'
$Base = '__BASE__'
$Query = '__CODE__'
$ClientId = '__CLIENT__'
$Ollama = '__HOST__'
$ModelName = '__MODEL__'

function Say($text, $color) { Write-Host $text -ForegroundColor $color }

Write-Host ''
Say '  质析 · 本机模型连接器' 'Cyan'
Say '  作用：云端页面用你电脑上的 Ollama 做分析，模型调用不经过云端。' 'DarkGray'
Say '  运行期间保持本窗口打开；关掉窗口就等于断开。' 'DarkGray'
Write-Host ''

Say "  正在检查本机 Ollama（$Ollama）…" 'DarkGray'
function Get-LocalModels {
    try {
        $tags = Invoke-RestMethod -Uri "$Ollama/api/tags" -TimeoutSec 8
        return @($tags.models | ForEach-Object { $_.name })
    } catch {
        return @()
    }
}
$models = Get-LocalModels
if ($models.Count -eq 0) {
    Say '  ✗ 连不上本机 Ollama，或还没有下载任何模型。' 'Red'
    Say '    请先从开始菜单打开 Ollama，等托盘出现羊驼图标；一个模型都没有的话，先执行：' 'Yellow'
    Say "    ollama pull $ModelName" 'Yellow'
    Write-Host ''
    exit 1
}
Say ("  ✓ 本机已有 {0} 个模型：{1}" -f $models.Count, ($models -join '、')) 'Green'

$qs = "client_id=$ClientId&wait=20"
if ($Query) { $qs = $qs + '&' + $Query }
$PollUrl = "$Base/api/model/local/relay/poll?$qs"
$ResultUrl = "$Base/api/model/local/relay/raw?client_id=$ClientId"
$RegisterUrl = "$Base/api/model/local/relay"
if ($Query) { $ResultUrl = $ResultUrl + '&' + $Query }

# 报到：让云端知道这台机器上有哪些模型。每次都重读一遍本地列表，
# 这样用户在另一边 ollama pull 之后，向导能自动看到新模型。
function Register-Self {
    $fresh = Get-LocalModels
    if ($fresh.Count -gt 0) { $script:models = $fresh }
    $body = @{
        client_id = $ClientId
        host = $Ollama
        models = @($models)
        version = 'connector'
        agent = $true
    } | ConvertTo-Json -Depth 4 -Compress
    $url = $RegisterUrl
    if ($Query) { $url = $url + '?' + $Query }
    try {
        Invoke-RestMethod -Uri $url -Method Post -ContentType 'application/json; charset=utf-8' `
            -Body ([Text.Encoding]::UTF8.GetBytes($body)) -TimeoutSec 20 | Out-Null
    } catch {
        Say "  ! 报到失败（稍后自动重试）：$($_.Exception.Message)" 'DarkYellow'
    }
}
Register-Self

$announced = $false
$rounds = 0
$pollFile = Join-Path $env:TEMP 'quality-connector-job.json'
while ($true) {
    $rounds = $rounds + 1
    if ($rounds % 3 -eq 0) { Register-Self }
    try {
        Invoke-WebRequest -Uri $PollUrl -UseBasicParsing -TimeoutSec 45 -OutFile $pollFile | Out-Null
    } catch [System.Net.WebException] {
        $code = 0
        if ($_.Exception.Response) { $code = [int]$_.Exception.Response.StatusCode }
        if ($code -eq 403) {
            Say '  ✗ 云端拒绝访问（403）。' 'Red'
            Say '    请用带 ?sharecode= 的分享链接重新打开页面，再下载一次连接器。' 'Yellow'
            break
        }
        Say "  ! 云端暂时连不上，5 秒后重试：$($_.Exception.Message)" 'DarkYellow'
        Start-Sleep -Seconds 5
        continue
    } catch {
        Say "  ! 请求异常，5 秒后重试：$($_.Exception.Message)" 'DarkYellow'
        Start-Sleep -Seconds 5
        continue
    }

    if (-not $announced) {
        Say '  ✓ 已连上云端，等待分析请求…（现在可以回到网页点「重新检测」）' 'Green'
        $announced = $true
    }
    # 用字节自己解码，避免 Invoke-WebRequest 按错误编码把中文请求体弄坏
    if ((Get-Item -LiteralPath $pollFile).Length -eq 0) { continue }
    try { $job = [IO.File]::ReadAllText($pollFile, [Text.Encoding]::UTF8) | ConvertFrom-Json } catch { continue }
    if (-not $job.id) { continue }

    $bodyFile = [IO.Path]::GetTempFileName()
    $replyFile = [IO.Path]::GetTempFileName()
    $ok = $true
    Say '  → 收到一次分析请求，正在让本机模型处理…' 'DarkGray'
    try {
        [IO.File]::WriteAllText($bodyFile, [string]$job.payload.json, (New-Object Text.UTF8Encoding($false)))
        Invoke-WebRequest -Uri $job.payload.url -Method Post `
            -ContentType 'application/json; charset=utf-8' `
            -InFile $bodyFile -OutFile $replyFile -UseBasicParsing -TimeoutSec 300 | Out-Null
        $size = (Get-Item $replyFile).Length
        Say ("  ✓ 完成（{0:N0} 字节），已回传" -f $size) 'DarkGray'
    } catch {
        $ok = $false
        Say "  ✗ 本机模型调用失败：$($_.Exception.Message)" 'Red'
        [IO.File]::WriteAllText($replyFile, $_.Exception.Message, (New-Object Text.UTF8Encoding($false)))
    }
    try {
        if ($ok) { $flag = '1' } else { $flag = '0' }
        $url = $ResultUrl + '&id=' + $job.id + '&ok=' + $flag
        Invoke-WebRequest -Uri $url -Method Post -ContentType 'text/plain; charset=utf-8' `
            -InFile $replyFile -UseBasicParsing -TimeoutSec 40 | Out-Null
    } catch {
        Say "  ! 结果回传失败：$($_.Exception.Message)" 'DarkYellow'
    }
    Remove-Item -LiteralPath $bodyFile, $replyFile -ErrorAction SilentlyContinue
    $announced = $false
}

Write-Host ''
Say '  连接器已退出。' 'DarkGray'
"""

CMD_HEAD = r"""@echo off
chcp 65001 >nul
title Quality Workbench - Local Model Connector
powershell -NoProfile -ExecutionPolicy Bypass -Command "$p='%~f0'; $s=Get-Content -LiteralPath $p -Raw -Encoding UTF8; $i=$s.LastIndexOf('#@PS'); if ($i -lt 0) { Write-Host 'script not found'; exit 1 }; $f=Join-Path $env:TEMP 'quality-local-connector.ps1'; Set-Content -LiteralPath $f -Value $s.Substring($i) -Encoding UTF8; & $f"
echo.
pause
exit /b 0
"""


def _clean(value: str, pattern: re.Pattern, fallback: str = "") -> str:
    value = (value or "").strip()
    return value if pattern.match(value) else fallback


def build(base_url: str, client_id: str, *, code: str = "", host: str = "",
          model: str = "") -> str:
    """生成可双击运行的 .cmd（UTF-8，CRLF，内嵌 PowerShell）。"""
    base = _clean(base_url.strip().rstrip("/"), SAFE_ORIGIN, "https://example.invalid")
    client = _clean(client_id, re.compile(r"^[A-Za-z0-9_-]{4,64}$"), "c0000000")
    # sharecode 作为查询串的一部分嵌进脚本，域名校验交给上游网关
    query = f"sharecode={code}" if SAFE_CODE.match(code or "") else ""
    body = (SCRIPT
            .replace("__BASE__", base)
            .replace("__CODE__", query)
            .replace("__CLIENT__", client)
            .replace("__HOST__", _clean(host, SAFE_ORIGIN, "http://127.0.0.1:11434"))
            .replace("__MODEL__", _clean(model, re.compile(r"^[A-Za-z0-9._:\-/]{1,64}$"), "本机模型")))
    text = CMD_HEAD + body
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def filename() -> str:
    return "quality-local-connector.cmd"


def b64(text: str) -> str:
    """给测试与调试用：脚本的 base64 形式。"""
    return base64.b64encode(text.encode("utf-8")).decode("ascii")
