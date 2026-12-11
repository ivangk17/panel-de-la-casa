# Panel de la casa: instalar, reiniciar o sacar. Lo llaman los .bat de la carpeta del panel.
param([Parameter(Mandatory = $true)][ValidateSet('instalar', 'reiniciar', 'sacar', 'estado', 'icono')][string]$Accion)

$Carpeta = Split-Path -Parent $PSScriptRoot
$Servidor = Join-Path $Carpeta 'servidor.py'
$Datos = Join-Path $Carpeta 'datos'
$Atajo = Join-Path ([Environment]::GetFolderPath('Startup')) 'Panel de la casa.lnk'
$Informe = Join-Path $Datos 'instalacion.txt'
$Icono = Join-Path ([Environment]::GetFolderPath('Desktop')) 'Casa.lnk'
$Puerto = 8765
$RouterScript = Join-Path $env:USERPROFILE 'router\router.ps1'
try {
  $cfg = Get-Content (Join-Path $Carpeta 'config.json') -Raw -Encoding UTF8 | ConvertFrom-Json
  if ($cfg.puerto) { $Puerto = [int]$cfg.puerto }
  if ($cfg.router_script) { $RouterScript = [Environment]::ExpandEnvironmentVariables($cfg.router_script) }
} catch { }
New-Item -ItemType Directory -Force -Path $Datos | Out-Null

function Anotar([string]$texto) {
  Write-Host $texto
  Add-Content -Path $Informe -Value ("[{0}] {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $texto) -Encoding UTF8
}

function Buscar-Pythonw {
  $candidatos = @('C:\Python313\pythonw.exe', "$env:LOCALAPPDATA\Programs\Python\Python313\pythonw.exe",
    "$env:ProgramFiles\Python313\pythonw.exe", 'C:\Python312\pythonw.exe',
    "$env:LOCALAPPDATA\Programs\Python\Python312\pythonw.exe", "$env:ProgramFiles\Python312\pythonw.exe")
  foreach ($c in $candidatos) { if (Test-Path $c) { return $c } }
  $py = Get-Command python.exe -ErrorAction SilentlyContinue | Where-Object { $_.Source -notmatch 'WindowsApps' } | Select-Object -First 1
  if ($py) {
    $w = Join-Path (Split-Path $py.Source) 'pythonw.exe'
    if (Test-Path $w) { return $w }
  }
  if (Get-Command py.exe -ErrorAction SilentlyContinue) {
    $exe = (& py.exe -3 -c "import sys; print(sys.executable)" 2>$null | Select-Object -First 1)
    if ($exe) {
      $w = Join-Path (Split-Path $exe) 'pythonw.exe'
      if (Test-Path $w) { return $w }
    }
  }
  return $null
}

function Leer-Estado {
  # directo a esta compu, sin pasar por ningún proxy
  try {
    $req = [System.Net.HttpWebRequest]::Create("http://127.0.0.1:$Puerto/api/estado")
    $req.Proxy = $null
    $req.Timeout = 4000
    $resp = $req.GetResponse()
    $lector = New-Object System.IO.StreamReader($resp.GetResponseStream(), [System.Text.Encoding]::UTF8)
    $json = $lector.ReadToEnd()
    $resp.Close()
    return ($json | ConvertFrom-Json)
  } catch { return $null }
}

function Detener {
  $hubo = $false
  $archivoPid = Join-Path $Datos 'panel.pid'
  if (Test-Path $archivoPid) {
    $id = 0
    $txt = Get-Content $archivoPid -Raw -ErrorAction SilentlyContinue
    if ($txt) { [int]::TryParse($txt.Trim(), [ref]$id) | Out-Null }
    $p = Get-Process -Id $id -ErrorAction SilentlyContinue
    if ($p -and $p.ProcessName -match '^pythonw?$') { Stop-Process -Id $id -Force; $hubo = $true }
    Remove-Item $archivoPid -ErrorAction SilentlyContinue
  }
  foreach ($proc in @(Get-CimInstance Win32_Process -Filter "Name='pythonw.exe' OR Name='python.exe'" -ErrorAction SilentlyContinue)) {
    if ($proc.CommandLine -and $proc.CommandLine.ToLower().Contains($Servidor.ToLower())) {
      Stop-Process -Id $proc.ProcessId -Force -ErrorAction SilentlyContinue
      $hubo = $true
    }
  }
  if ($hubo) { Start-Sleep -Seconds 1 }
  return $hubo
}

function Iniciar([string]$pyw) {
  Start-Process -FilePath $pyw -ArgumentList ('"' + $Servidor + '"') -WorkingDirectory $Carpeta
  for ($i = 0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 500
    $e = Leer-Estado
    if ($e) { return $e }
  }
  return $null
}

function Crear-Icono {
  # Icono "Casa" en el escritorio: abre el panel en su propia ventana, como una app
  $navegadores = @("$env:ProgramFiles\BraveSoftware\Brave-Browser\Application\brave.exe",
    "${env:ProgramFiles(x86)}\BraveSoftware\Brave-Browser\Application\brave.exe",
    "$env:LOCALAPPDATA\BraveSoftware\Brave-Browser\Application\brave.exe",
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe")
  $nav = $navegadores | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
  $ico = Join-Path $Carpeta 'casa.ico'
  try {
    $sh = New-Object -ComObject WScript.Shell
    $l = $sh.CreateShortcut($Icono)
    if ($nav) {
      $l.TargetPath = $nav
      $l.Arguments = "--app=http://localhost:$Puerto/"
    } else {
      $l.TargetPath = "http://localhost:$Puerto/"
    }
    if (Test-Path $ico) { $l.IconLocation = "$ico,0" }
    $l.Description = 'Panel de la casa'
    $l.Save()
    Anotar "Icono en el escritorio: $Icono"
  } catch { Anotar "AVISO: no pude crear el icono del escritorio ($($_.Exception.Message))." }
}

function Contar-Direcciones($e) {
  Write-Host ''
  Write-Host '  En esta compu:  ' -NoNewline; Write-Host "http://localhost:$Puerto" -ForegroundColor Cyan
  if ($e -and $e.url_lan) {
    Write-Host '  En el celu:     ' -NoNewline; Write-Host $e.url_lan -ForegroundColor Cyan -NoNewline
    Write-Host '  (con el celu en el Wi-Fi de casa)'
  }
  Write-Host ''
}

switch ($Accion) {
  'instalar' {
    Anotar "Instalando el panel en $Carpeta"
    $pyw = Buscar-Pythonw
    if (-not $pyw) { Anotar 'ERROR: no encontré Python (pythonw.exe). Avisale a Claude.'; exit 9 }
    Anotar "Python: $pyw"
    if (Test-Path $RouterScript) { Anotar "Herramienta del router: $RouterScript" }
    else { Anotar "AVISO: no encontré $RouterScript. El panel abre igual, pero sin la lista de equipos." }
    if (Detener) { Anotar 'Había un panel corriendo: lo apagué para arrancar el nuevo.' }
    try {
      $sh = New-Object -ComObject WScript.Shell
      $l = $sh.CreateShortcut($Atajo)
      $l.TargetPath = $pyw
      $l.Arguments = '"' + $Servidor + '"'
      $l.WorkingDirectory = $Carpeta
      $l.Description = 'Panel de la casa (arranca solo al entrar a Windows)'
      $l.Save()
      Anotar "Arranque automático: $Atajo"
    } catch { Anotar "ERROR: no pude crear el acceso de inicio ($($_.Exception.Message))." }
    $e = Iniciar $pyw
    if (-not $e) {
      Anotar 'ERROR: el panel no arrancó. Mirá datos\panel.log o avisale a Claude.'
      exit 1
    }
    Anotar ("OK: panel {0} andando. Para el celu: {1}" -f $e.version, $e.url_lan)
    Crear-Icono
    Write-Host ''
    Write-Host '  Si Windows pregunta si deja que Python use la red: tocá "Permitir acceso".' -ForegroundColor Yellow
    Write-Host '  (Sin eso, el celu no puede abrir el panel.)' -ForegroundColor Yellow
    Contar-Direcciones $e
    Start-Process "http://localhost:$Puerto"
  }
  'reiniciar' {
    $pyw = Buscar-Pythonw
    if (-not $pyw) { Anotar 'ERROR: no encontré Python (pythonw.exe).'; exit 9 }
    Detener | Out-Null
    $e = Iniciar $pyw
    if ($e) { Anotar 'Panel reiniciado.'; Contar-Direcciones $e }
    else { Anotar 'ERROR: el panel no volvió a arrancar. Mirá datos\panel.log o avisale a Claude.'; exit 1 }
  }
  'sacar' {
    $hubo = Detener
    if (Test-Path $Atajo) { Remove-Item $Atajo -Force }
    if (Test-Path $Icono) { Remove-Item $Icono -Force }
    Anotar ('Panel sacado: ya no arranca con Windows' + $(if ($hubo) { ' y quedó apagado.' } else { '.' }))
    Write-Host ''
    Write-Host '  Falta (si querés):'
    Write-Host '  - En el celu: mantené apretado el ícono "Casa" y tocá Desinstalar.'
    Write-Host '  - En la compu: abrí la app Casa, menú de arriba a la derecha, Desinstalar.'
    Write-Host "  - Borrar la carpeta $Carpeta (ahí están los nombres y el historial)."
    Write-Host '  Para volver a ponerlo: doble clic en instalar-panel.bat'
  }
  'icono' {
    Crear-Icono
    Write-Host ''
    Write-Host '  Listo: en el escritorio quedó el ícono "Casa". Doble clic y se abre el panel en su propia ventana.' -ForegroundColor Cyan
  }
  'estado' {
    $e = Leer-Estado
    if ($e) { Write-Host ("Panel andando (version {0})." -f $e.version); Contar-Direcciones $e }
    else { Write-Host 'El panel no está respondiendo.' }
    if (Test-Path $Atajo) { Write-Host 'Arranca solo con Windows: sí.' } else { Write-Host 'Arranca solo con Windows: no.' }
  }
}
