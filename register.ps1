# Registriert den Panda-J2534-Treiber unter PassThruSupport.04.04 (32- und 64-Bit-Sicht).
# Als Administrator ausfuehren.  Rueckgaengig:  register.ps1 -Remove
param([switch]$Remove)

$dll      = Join-Path $PSScriptRoot 'panda_j2534.dll'
$key      = 'PANDA_white'          # Registry-Schluessel + VCI-Name in ODIS
$vciName  = 'PANDA_white'
$vendor   = 'Comma.AI'
$oldKeys  = @('comma panda')       # fruehere Namen, werden mit aufgeraeumt
$roots = @('HKLM:\SOFTWARE\WOW6432Node\PassThruSupport.04.04',   # 32-Bit-Sicht (der VW-Layer liest diese)
           'HKLM:\SOFTWARE\PassThruSupport.04.04')               # 64-Bit-Sicht

# Laufende Backends (auch aus aelteren Versionen/Ordnern) beenden, sonst bedient ein altes
# Backend die neue DLL. / Stop running backends (also from older versions/folders).
Get-CimInstance Win32_Process -Filter "Name like 'python%'" -ErrorAction SilentlyContinue |
  Where-Object { $_.CommandLine -match 'panda_j2534_backend\.py' } |
  ForEach-Object {
    try { Stop-Process -Id $_.ProcessId -Force -ErrorAction Stop; "Backend beendet / stopped: PID $($_.ProcessId)" } catch {}
  }

foreach ($r in $roots) {
  # alte Namen immer entfernen
  foreach ($ok in $oldKeys) {
    $op = Join-Path $r $ok
    if (Test-Path $op) { Remove-Item $op -Recurse -Force; "alt entfernt: $op" }
  }
  $path = Join-Path $r $key
  if ($Remove) {
    if (Test-Path $path) { Remove-Item $path -Recurse -Force; "entfernt: $path" }
    continue
  }
  if (-not (Test-Path $dll)) { throw "panda_j2534.dll fehlt neben register.ps1 - erst build_dll.bat ausfuehren." }
  if (-not (Test-Path $r)) { New-Item $r -Force | Out-Null }
  New-Item $path -Force | Out-Null
  New-ItemProperty $path -Name 'Name'            -Value $vciName -PropertyType String -Force | Out-Null
  New-ItemProperty $path -Name 'Vendor'          -Value $vendor  -PropertyType String -Force | Out-Null
  New-ItemProperty $path -Name 'FunctionLibrary' -Value $dll     -PropertyType String -Force | Out-Null
  New-ItemProperty $path -Name 'CAN'             -Value 1 -PropertyType DWord -Force | Out-Null
  New-ItemProperty $path -Name 'ISO15765'        -Value 1 -PropertyType DWord -Force | Out-Null
  "registriert: $path  Name=$vciName Vendor=$vendor -> $dll"
}
