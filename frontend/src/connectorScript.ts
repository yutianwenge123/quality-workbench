/**
 * 「本机模型连接器」.cmd 的前端本地生成器。
 *
 * 为什么不走服务端下载：托管网关的 WAF 会拦截「疑似可执行文件下载」——凡是吐过
 * 脚本原文、带 .cmd 字样、甚至连续请求同一 URL 的接口都会被 403（实测）。而连接器
 * 脚本本身是静态的，只有五个变量（站点/分享码/身份/本机地址/模型名），全部在浏览器
 * 里就知道。所以直接在前端拼好、用 Blob 触发下载：零网络请求，永远可用。
 *
 * 注意：`server/relay_agent.py` 里有同一份模板（供单测与调试），
 * 改脚本时两边要同步改。
 */

const SCRIPT = `#@PS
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
        Invoke-RestMethod -Uri $url -Method Post -ContentType 'application/json; charset=utf-8' \`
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
        Invoke-WebRequest -Uri $job.payload.url -Method Post \`
            -ContentType 'application/json; charset=utf-8' \`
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
        Invoke-WebRequest -Uri $url -Method Post -ContentType 'text/plain; charset=utf-8' \`
            -InFile $replyFile -UseBasicParsing -TimeoutSec 40 | Out-Null
    } catch {
        Say "  ! 结果回传失败：$($_.Exception.Message)" 'DarkYellow'
    }
    Remove-Item -LiteralPath $bodyFile, $replyFile -ErrorAction SilentlyContinue
    $announced = $false
}

Write-Host ''
Say '  连接器已退出。' 'DarkGray'
`;

const CMD_HEAD = [
  '@echo off',
  'chcp 65001 >nul',
  'title Quality Workbench - Local Model Connector',
  // .cmd 自解包：批处理部分结束后退出，PowerShell 体挂在 #@PS 标记之后
  //（注意用 LastIndexOf：-Command 字符串里也出现了 #@PS）
  'powershell -NoProfile -ExecutionPolicy Bypass -Command "$p=\'%~f0\'; $s=Get-Content -LiteralPath $p -Raw -Encoding UTF8; $i=$s.LastIndexOf(\'#@PS\'); if ($i -lt 0) { Write-Host \'script not found\'; exit 1 }; $f=Join-Path $env:TEMP \'quality-local-connector.ps1\'; Set-Content -LiteralPath $f -Value $s.Substring($i) -Encoding UTF8; & $f"',
  'echo.',
  'pause',
  'exit /b 0',
  '',
].join('\r\n');

function clean(value: string | undefined | null, pattern: RegExp, fallback = ''): string {
  const v = (value || '').trim();
  return pattern.test(v) ? v : fallback;
}

export function buildConnectorCmd(input: {
  base: string;
  client: string;
  code?: string;
  host?: string;
  model?: string;
}): string {
  const base = clean(input.base, /^https?:\/\/[A-Za-z0-9.-]+(:\d+)?$/, 'https://example.invalid').replace(/\/+$/, '');
  const client = clean(input.client, /^[A-Za-z0-9_-]{4,64}$/, 'c0000000');
  const query = /^[A-Za-z0-9_-]{1,64}$/.test((input.code || '').trim())
    ? `sharecode=${input.code!.trim()}`
    : '';
  const host = clean(input.host, /^https?:\/\/[A-Za-z0-9.-]+(:\d+)?$/, 'http://127.0.0.1:11434');
  const model = clean(input.model, /^[A-Za-z0-9._:/-]{1,64}$/, '本机模型');
  const body = SCRIPT.replace('__BASE__', base)
    .replace('__CODE__', query)
    .replace('__CLIENT__', client)
    .replace('__HOST__', host)
    .replace('__MODEL__', model);
  return (CMD_HEAD + body).replace(/\r?\n/g, '\r\n');
}

/** 生成并触发下载：base64 解码之类的都不需要，纯本地拼装。 */
export function downloadConnectorCmd(input: {
  base: string;
  client: string;
  code?: string;
  host?: string;
  model?: string;
}): void {
  const text = buildConnectorCmd(input);
  const url = URL.createObjectURL(
    new Blob([new TextEncoder().encode(text)], { type: 'application/octet-stream' }),
  );
  const link = document.createElement('a');
  link.href = url;
  link.download = 'quality-local-connector.cmd';
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 30_000);
}
