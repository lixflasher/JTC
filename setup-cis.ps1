# Run after the first import. Check only unless the user confirms the new DSN by name.
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
trap {
    Write-Host ("个人 CIS 配置未完成。"+$_.Exception.Message) -ForegroundColor Yellow
    exit 1
}
$name = 'JLC_Personal_166'
$base = Join-Path $PSScriptRoot 'outputs\JLC_CIS'
$db = Join-Path $base 'JLC_Personal.mdb'
$key = "HKCU:\Software\ODBC\ODBC.INI\$name"
function Get-JtcLibrarySnapshot {
    foreach ($directory in (Join-Path $PSScriptRoot 'outputs'), $base) {
        if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
            throw '请先启动 JTC 并向默认个人库成功导入一颗器件。'
        }
        if ((Get-Item -LiteralPath $directory -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw '个人库目录指向其他位置，未配置数据源。'
        }
    }
    $digests = foreach ($file in '.jlc-cadence166','JLC_Library.olb','JLC_Personal.dbc','JLC_Personal.mdb') {
        $path = Join-Path $base $file
        if (-not (Test-Path -LiteralPath $path -PathType Leaf)) {
            throw '请先启动 JTC 并向默认个人库成功导入一颗器件。'
        }
        $item = Get-Item -LiteralPath $path -Force
        if (($item.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $item.LinkType -eq 'HardLink') {
            throw "文件 $file 有其他链接，未配置数据源。"
        }
        if ($file -ne '.jlc-cadence166' -and $item.Length -eq 0) { throw "文件 $file 为空，请先在 JTC 中体检。" }
        $stream = [IO.File]::OpenRead($path)
        $sha = [Security.Cryptography.SHA256]::Create()
        try { [Convert]::ToBase64String($sha.ComputeHash($stream)) }
        finally { $sha.Dispose(); $stream.Dispose() }
    }
    $options = New-Object System.Xml.XmlReaderSettings
    $options.DtdProcessing = [System.Xml.DtdProcessing]::Prohibit
    $options.XmlResolver = $null
    $options.CloseInput = $true
    $reader = [System.Xml.XmlReader]::Create([IO.File]::OpenRead((Join-Path $base 'JLC_Personal.dbc')),$options)
    try {
        $xml = New-Object System.Xml.XmlDocument
        $xml.XmlResolver = $null
        $xml.Load($reader)
    } finally { $reader.Dispose() }
    $source = $xml.DocumentElement.SelectNodes('DSNName')
    $table = $xml.DocumentElement.SelectNodes('DbTableCfg')
    if ($source.Count -ne 1 -or $source[0].InnerText -cne $name -or $table.Count -ne 1 -or
        $table[0].SelectNodes('TableName').Count -ne 1 -or $table[0].SelectSingleNode('TableName').InnerText -cne 'JLC_Parts') {
        throw '个人 DBC 的数据源或数据表不匹配，请在 JTC 中体检。'
    }
    return $digests -join ','
}
if ($db -match '[;{}]') { throw '目录含 ODBC 保留字符，请选择普通本地目录。' }
$before = Get-JtcLibrarySnapshot
if (Test-Path -LiteralPath $key) {
    $old = Get-ItemPropertyValue -LiteralPath $key -Name 'DBQ'
    if ($old -ieq $db) { Write-Output '已有同路径的数据源，无需配置。'; exit 0 }
    throw '[DSN_CONFLICT] 存在同名用户数据源，请从原安装目录启动。没有改动已有的配置。'
}
if (Get-OdbcDsn | Where-Object Name -EQ $name) { throw '[DSN_CONFLICT] 已有同名 ODBC 数据源，不覆盖。' }
$driver = 'Microsoft Access Driver (*.mdb)'
if (-not (Get-OdbcDriver -Platform '32-bit' | Where-Object Name -EQ $driver)) {
    throw '缺少 32 位 Access MDB 驱动，未进行配置。'
}
Write-Output "将为当前用户新增 32 位数据源 $name"
Write-Output $db
if ($CheckOnly) { Write-Output '[SETUP_READY] 仅检查，未写入。'; exit 0 }
if ((Read-Host '输入 JTC 确认创建，直接回车取消') -cne 'JTC') { exit 0 }
if ((Get-JtcLibrarySnapshot) -cne $before) { throw '确认期间库文件已变化，取消创建。请在导入完成后重新检查。' }
if (Test-Path -LiteralPath $key) { throw '配置在确认期间已变化，取消创建。' }
if (Get-OdbcDsn | Where-Object Name -EQ $name) { throw '数据源已存在，取消创建。' }
Add-OdbcDsn -Name $name -DriverName $driver -DsnType User -Platform '32-bit' -SetPropertyValue @("DBQ=$db")
if ((Get-ItemPropertyValue -LiteralPath $key -Name 'DBQ') -ine $db) {
    throw '创建后路径不符合预期，请检查用户数据源。'
}
Write-Output '已创建个人数据源。请在 JTC 中打开个人 CIS。'
exit 0
