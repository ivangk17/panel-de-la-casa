# Solo mira (no cambia nada): si Windows deja que el celu llegue al panel.
$sal = Join-Path (Split-Path -Parent $PSScriptRoot) 'datos\revision-red.txt'
$lineas = @()
$lineas += "Fecha: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
try {
  Get-NetConnectionProfile | ForEach-Object { $lineas += "Red: $($_.Name) | tipo: $($_.NetworkCategory) | interfaz: $($_.InterfaceAlias)" }
} catch { $lineas += "Red: no pude leer ($($_.Exception.Message))" }
try {
  $reglas = Get-NetFirewallRule -Direction Inbound -ErrorAction Stop | Where-Object { $_.DisplayName -match 'python' }
  foreach ($r in $reglas) {
    $app = ($r | Get-NetFirewallApplicationFilter).Program
    $lineas += "Regla: $($r.DisplayName) | activa: $($r.Enabled) | accion: $($r.Action) | perfiles: $($r.Profile) | programa: $app"
  }
  if (-not $reglas) { $lineas += 'Reglas de Python: ninguna' }
} catch { $lineas += "Reglas: no pude leer ($($_.Exception.Message))" }
try {
  $escucha = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction Stop
  foreach ($e in $escucha) { $lineas += "Escuchando: $($e.LocalAddress):$($e.LocalPort) (proceso $($e.OwningProcess))" }
} catch { $lineas += 'Escuchando: nada en el puerto 8765' }
$lineas | Set-Content -Path $sal -Encoding UTF8
$lineas | ForEach-Object { Write-Host $_ }
