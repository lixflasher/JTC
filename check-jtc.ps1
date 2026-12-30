# Check only the distributed files. No EXE, DSN, CAD, network, user libraries or write probes.
$ErrorActionPreference = 'Stop'
trap {
    Write-Host "[CHECK_FAILED] $($_.Exception.Message)" -ForegroundColor Yellow
    Write-Host '建议从可信压缩包重新解压到新目录，保留原目录和个人库。'
    exit 1
}

function Get-JtcStaticFile([string]$Relative) {
    $path = $PSScriptRoot
    foreach ($piece in $Relative.Split('/')) {
        if ($piece -notmatch '^[\p{L}0-9_+.-]+$' -or $piece.EndsWith('.')) { throw '清单路径无效。' }
        $path = [IO.Path]::Combine($path, $piece)
        if ([IO.File]::GetAttributes($path) -band [IO.FileAttributes]::ReparsePoint) { throw '路径包含重定向。' }
    }
    return $path
}

$manifest = Get-JtcStaticFile 'notices/files.sha256'
$lines = [IO.File]::ReadAllLines($manifest, [Text.Encoding]::UTF8)
if ($lines.Length -lt 2 -or $lines[0] -cnotmatch '^JTC ([0-9a-z.-]+) ([1-9][0-9]*)$') {
    throw '文件校验清单不完整。'
}
$version = $Matches[1]
$count = [int]$Matches[2]
if ($count -ne ($lines.Length - 1)) { throw '文件校验清单的行数有误。' }
$top = 'JTC.exe','README.md','LICENSE','使用教程.html','Check-JTC.cmd','check-jtc.ps1','Setup-CIS.cmd','setup-cis.ps1'
$files = @{}
foreach ($line in $lines[1..$count]) {
    if ($line -cnotmatch '^([a-f0-9]{64})  (.+)$') { throw '文件校验清单格式错误。' }
    $name = $Matches[2]
    $hash = $Matches[1]
    if (($name -cnotin $top -and $name -cnotmatch '^(runtime|notices)/') -or $files.ContainsKey($name)) {
        throw '文件校验清单含范围外或重复的路径。'
    }
    $files[$name] = $hash
}
foreach ($required in $top + @('runtime/ui/index.html','runtime/library_bridge.tcl','runtime/cis_index.ps1')) {
    if (-not $files.ContainsKey($required)) { throw "清单缺少 $required。" }
}
Write-Host "正在核对 JTC $version 的 $count 个随包文件…"
$sha = [Security.Cryptography.SHA256]::Create()
$bad = 0
try {
    foreach ($name in ($files.Keys | Sort-Object)) {
        try {
            $file = Get-JtcStaticFile $name
            $stream = [IO.File]::OpenRead($file)
            try { $actual = [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-','') }
            finally { $stream.Dispose() }
            if ($actual -eq $files[$name]) { continue }
            $status = 'CHANGED'
        } catch [IO.FileNotFoundException], [IO.DirectoryNotFoundException] {
            $status = 'MISSING'
        } catch {
            $status = 'UNREADABLE'
        }
        $bad++
        if ($bad -le 12) { Write-Host "[$status] $name" -ForegroundColor Yellow }
    }
} finally { $sha.Dispose() }
if ($bad) {
    throw "共 $bad 项异常，最多列出 12 项。MISSING 缺失，CHANGED 内容有变化，UNREADABLE 无法读取。"
}
Write-Host "[FILES_OK] JTC $version · 已核对 $count 个文件。可启动 JTC.exe，进入「环境与库体检」检查 16.6。"
exit 0
