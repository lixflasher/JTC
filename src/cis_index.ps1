param([string]$Database, [string]$Payload)
$ErrorActionPreference = "Stop"
$data = [IO.File]::ReadAllText($Payload) | ConvertFrom-Json
$builder = New-Object System.Data.OleDb.OleDbConnectionStringBuilder
$builder.Provider = "Microsoft.Jet.OLEDB.4.0"
$builder["Data Source"] = $Database
$create = -not [IO.File]::Exists($Database)
if ($create) {
    $catalog = New-Object -ComObject ADOX.Catalog
    [void]$catalog.Create($builder.ConnectionString)
    $catalog.ActiveConnection.Close()
    [void][Runtime.InteropServices.Marshal]::FinalReleaseComObject($catalog)
}
$conn = New-Object System.Data.OleDb.OleDbConnection($builder.ConnectionString)
$conn.Open()
try {
    $cmd = $conn.CreateCommand()
    $fields = @($data.fields | ForEach-Object { "[$_]" })
    if ($create) {
        $columns = ($fields | ForEach-Object { "$_ TEXT(255)" }) -join ","
        $cmd.CommandText = "CREATE TABLE [JLC_Parts] ($columns, PRIMARY KEY ([Part Number]))"
        [void]$cmd.ExecuteNonQuery()
    }
    $existing = @{}
    $expected = @{}
    foreach ($row in $data.rows) {
        if (-not $row[0] -or $expected.ContainsKey($row[0])) { throw "UNMANAGED_ROW" }
        $expected[$row[0]] = $true
    }
    $cmd.CommandText = "SELECT $($fields -join ',') FROM [JLC_Parts]"
    $reader = $cmd.ExecuteReader()
    try {
        while ($reader.Read()) {
            $values = New-Object object[] $fields.Count
            [void]$reader.GetValues($values)
            if (-not $expected.ContainsKey($values[0]) -or $existing.ContainsKey($values[0])) {
                throw "UNMANAGED_ROW"
            }
            $existing[$values[0]] = $values
        }
    } finally {
        $reader.Dispose()
    }
    $placeholders = (@("?") * $fields.Count) -join ","
    $tx = $null
    foreach ($row in $data.rows) {
        $prior = $existing[$row[0]]
        if ($prior) {
            $same = $true
            for ($i=1; $i -lt $fields.Count; $i++) {
                if ([string]$row[$i] -cne [string]$prior[$i]) {
                    $same = $false
                    break
                }
            }
            if ($same) { continue }
        }
        if (-not $tx) {
            $tx = $conn.BeginTransaction()
            $cmd.Transaction = $tx
        }
        $cmd.Parameters.Clear()
        $first = 0
        if ($prior) {
            $first = 1
            $assignments = ($fields[1..($fields.Count-1)] | ForEach-Object { "$_=?" }) -join ","
            $cmd.CommandText = "UPDATE [JLC_Parts] SET $assignments WHERE [Part Number]=?"
        } else {
            $cmd.CommandText = "INSERT INTO [JLC_Parts] ($($fields -join ',')) VALUES ($placeholders)"
        }
        for ($i=$first; $i -lt $fields.Count; $i++) {
            $param = $cmd.Parameters.Add("p$i",[Data.OleDb.OleDbType]::VarWChar,255)
            if ([string]::IsNullOrEmpty($row[$i])) {
                $param.Value = [DBNull]::Value
            } else {
                if ($row[$i].Length -gt 255) { throw "CIS field too long: $($fields[$i])" }
                $param.Value = $row[$i]
            }
        }
        if ($prior) {
            [void]$cmd.Parameters.AddWithValue("code",[string]$row[0])
        }
        if ($cmd.ExecuteNonQuery() -ne 1) { throw "CIS row write failed: $($row[0])" }
    }
    if ($tx) { $tx.Commit() }
} finally {
    $conn.Dispose()
}
