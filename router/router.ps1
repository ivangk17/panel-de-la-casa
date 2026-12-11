<#
  router.ps1 - Control del modem Sagemcom F@ST 3890 (Personal / Telecom)

  Uso (en PowerShell):
    powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\router\router.ps1" dispositivos
    powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\router\router.ps1" wifi
    powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\router\router.ps1" respaldo
    powershell -NoProfile -ExecutionPolicy Bypass -File "$HOME\router\router.ps1" reiniciar -Confirmar

  La clave del router se lee del Administrador de credenciales de Windows
  (objetivo "router-sagemcom", guardada con: cmdkey /generic:router-sagemcom /user:custadmin /pass).
  El script nunca muestra ni guarda claves: las del Wi-Fi quedan como [REDACTADO] en el respaldo.
  Si el login falla, NO reintenta (el router bloquea 5 minutos tras varios intentos).
#>
param(
  [Parameter(Position = 0)]
  [ValidateSet('dispositivos', 'wifi', 'respaldo', 'reiniciar', 'verificar', 'paginas', 'bloquear', 'desbloquear', 'dns', 'seguridad', 'ayuda')]
  [string]$Comando = 'ayuda',
  [switch]$Confirmar,
  [string[]]$Paginas = @(),
  [string]$Mac = '',
  [string]$Nombre = '',
  [string]$Servidores = ''
)

$ErrorActionPreference = 'Stop'
$RouterHost = '192.168.0.1'
$Router     = "https://$RouterHost"
$CredTarget = 'router-sagemcom'
$Carpeta    = Join-Path $HOME 'router'
$IsPS7      = $PSVersionTable.PSVersion.Major -ge 6

if ($Comando -eq 'ayuda') {
  Write-Host "Comandos: dispositivos | wifi | respaldo | reiniciar -Confirmar | verificar | bloquear -Mac AA:BB:.. -Confirmar | desbloquear -Mac AA:BB:.."
  return
}
$SoloVerificar = ($Comando -eq 'verificar')

# ---------- Credencial desde el Administrador de credenciales ----------
if (-not ('CredMan' -as [type])) {
  Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class CredMan {
  [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
  public struct CREDENTIAL {
    public int Flags; public int Type; public string TargetName; public string Comment;
    public System.Runtime.InteropServices.ComTypes.FILETIME LastWritten;
    public int CredentialBlobSize; public IntPtr CredentialBlob; public int Persist;
    public int AttributeCount; public IntPtr Attributes; public string TargetAlias; public string UserName;
  }
  [DllImport("advapi32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
  public static extern bool CredRead(string target, int type, int flags, out IntPtr cred);
  [DllImport("advapi32.dll")]
  public static extern void CredFree(IntPtr cred);
  public static string[] Read(string target) {
    IntPtr p;
    if (!CredRead(target, 1, 0, out p)) return null;
    try {
      CREDENTIAL c = (CREDENTIAL)Marshal.PtrToStructure(p, typeof(CREDENTIAL));
      string pass = c.CredentialBlobSize > 0 ? Marshal.PtrToStringUni(c.CredentialBlob, c.CredentialBlobSize / 2) : "";
      return new string[] { c.UserName, pass };
    } finally { CredFree(p); }
  }
}
"@
}

# ---------- HTTPS al router (certificado autofirmado, solo para 192.168.0.1) ----------
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11 -bor [Net.SecurityProtocolType]::Tls
if (-not $IsPS7 -and -not ('RouterCertPolicy' -as [type])) {
  Add-Type -TypeDefinition @"
using System.Net;
using System.Security.Cryptography.X509Certificates;
public class RouterCertPolicy : ICertificatePolicy {
  public bool CheckValidationResult(ServicePoint sp, X509Certificate cert, WebRequest req, int problem) {
    return sp.Address.Host == "192.168.0.1";
  }
}
"@
  [Net.ServicePointManager]::CertificatePolicy = New-Object RouterCertPolicy
}

if ($SoloVerificar) {
  # No se conecta al router: solo revisa la credencial guardada, sin mostrarla
  $c = [CredMan]::Read($CredTarget)
  if (-not $c) { Write-Host "No hay credencial guardada con el nombre $CredTarget." }
  else { Write-Host "Credencial guardada -> usuario: $($c[0]) | largo de la clave: $($c[1].Length) caracteres" }
  $c = $null
  return
}

$script:S = New-Object Microsoft.PowerShell.Commands.WebRequestSession

$script:UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36'
$script:Csrf = $null

function Invoke-Router([string]$Path, [string]$Method = 'GET', $Body = $null, [string]$Referer = "$Router/main.php", [switch]$Ajax) {
  $h = @{ Referer = $Referer }
  if ($Method -eq 'POST') { $h.Origin = $Router }
  if ($Ajax) {
    $h['X-Requested-With'] = 'XMLHttpRequest'
    if ($script:Csrf) { $h['X-Csrf-Token'] = $script:Csrf }
  }
  $p = @{ Uri = "$Router/$Path"; Method = $Method; WebSession = $script:S; UseBasicParsing = $true; TimeoutSec = 25
          UserAgent = $script:UA; Headers = $h }
  if ($Body) { $p.Body = $Body }
  if ($IsPS7) { $p.SkipCertificateCheck = $true }
  Invoke-WebRequest @p
}

function Get-CsrfToken {
  # El panel pide el token con un HEAD a este archivo y lo manda en cada accion AJAX
  try {
    $r = Invoke-Router 'actionHandler/ajax_at_a_glance.php' 'HEAD'
    $v = $r.Headers['X-Csrf-Token']
    if ($v -is [array]) { $v = $v[0] }
    $script:Csrf = $v
  } catch { $script:Csrf = $null }
}

function Connect-Router {
  $c = [CredMan]::Read($CredTarget)
  if (-not $c) { throw "No encontre la credencial '$CredTarget'. Guardala con: cmdkey /generic:$CredTarget /user:custadmin /pass" }
  $user = $c[0].ToLower()                                                        # el panel pasa el usuario a minuscula
  $b64  = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($c[1]))     # y la clave en Base64(UTF-8)
  $largoClave = $c[1].Length
  $c = $null
  $r0 = Invoke-Router 'index.php' -Referer "$Router/"
  $r1 = Invoke-Router 'check.php' 'POST' @{ username = $user; password = $b64 } -Referer "$Router/index.php"
  $b64 = $null
  $t = (Invoke-Router 'at_a_glance.php').Content
  if (($t -notmatch 'SSID') -or $t -match 'check\.php' -or $t -match 'type="password"[^>]*name="password"') {
    # Diagnostico sin datos sensibles: nunca muestra la clave ni valores de cookies
    $cookies = @($script:S.Cookies.GetCookies([Uri]$Router) | ForEach-Object { $_.Name })
    $txt = Get-Text $r1.Content
    $aviso = [regex]::Matches($txt, '(?i)[^.]{0,60}(incorrect|invalid|locked|bloque|intent|attempt|wrong|error|another user|logged)[^.]{0,60}') |
             Select-Object -First 3 | ForEach-Object { $_.Value.Trim() }
    Write-Host "--- Diagnostico (pasaselo a Claude) ---"
    Write-Host "Usuario guardado: $user | largo de la clave guardada: $largoClave caracteres"
    $fin = if ($r1.BaseResponse.ResponseUri) { $r1.BaseResponse.ResponseUri.AbsolutePath } else { $r1.BaseResponse.RequestMessage.RequestUri.AbsolutePath }
    Write-Host "index.php: $($r0.StatusCode) | check.php: $($r1.StatusCode), termino en: $fin"
    Write-Host "Nombres de cookies recibidas: $($cookies -join ', ')"
    Write-Host "at_a_glance.php: $($t.Length) caracteres"
    Write-Host "Mensajes del router: $($aviso -join ' || ')"
    Write-Host "---------------------------------------"
    throw "El router rechazo el login. No reintento para no bloquearte."
  }
  Get-CsrfToken
}

function Disconnect-Router { try { $null = Invoke-Router 'home_loggedout.php' } catch {} }

function Get-Text([string]$h) {
  (($h -replace '(?s)<script.*?</script>', '') -replace '<[^>]+>', ' ' -replace '&nbsp;', ' ' -replace '\s+', ' ').Trim()
}

function Get-Sel([string]$h, [string]$id) {
  $m = [regex]::Match($h, "(?is)<select[^>]*\b(id|name)=""$id""[^>]*>(.*?)</select>")
  if (-not $m.Success) { return $null }
  foreach ($o in [regex]::Matches($m.Groups[2].Value, '(?is)<option([^>]*)>(.*?)</option>')) {
    if ($o.Groups[1].Value -match 'selected') { return (Get-Text $o.Groups[2].Value) }
  }
  return $null
}

function Get-Radio([string]$h, [string]$name) {
  foreach ($m in [regex]::Matches($h, "(?is)<input[^>]*name=""$([regex]::Escape($name))""[^>]*>")) {
    if ($m.Value -match 'checked' -and $m.Value -match 'value="([^"]*)"') { return $Matches[1] }
  }
  return $null
}

function Get-Check([string]$h, [string]$id) {
  $m = [regex]::Match($h, "(?is)<input[^>]*id=""$id""[^>]*>")
  if (-not $m.Success) { return $null }
  return ($m.Value -match 'checked')
}

function Get-Dispositivos {
  $h = (Invoke-Router 'connected_devices_computers.php').Content
  $out = @()
  foreach ($t in [regex]::Matches($h, '(?is)<table.*?</table>')) {
    $estado = if ($t.Value -match 'RSSI') { 'Conectado' } else { 'Desconectado (reciente)' }
    foreach ($r in [regex]::Matches($t.Value, '(?is)<tr[^>]*>(.*?)</tr>')) {
      $txt = Get-Text $r.Groups[1].Value
      $mi = [regex]::Match($txt, '^(?<host>.+?)\s*IPV4[^\d]*(?<ip>\d+\.\d+\.\d+\.\d+)\s*MAC\s*Address\s*(?<mac>[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5})')
      if (-not $mi.Success) { continue }
      $rssi = [regex]::Match($txt, '-\d+ dBm').Value
      $con  = [regex]::Match($txt, 'Wi-Fi 2\.4G|Wi-Fi 5G|Ethernet|MoCA').Value
      $out += [pscustomobject]@{
        Nombre = $mi.Groups['host'].Value; IP = $mi.Groups['ip'].Value; MAC = $mi.Groups['mac'].Value
        Conexion = $con; Senal = $rssi; Estado = $estado; Bloqueado = $false
      }
    }
  }
  try {
    $b = Get-Bloqueos
    foreach ($d in $out) { if ($b.Bloqueados.ContainsKey($d.MAC.ToUpper())) { $d.Bloqueado = $true } }
  } catch { }
  $out
}

# ---------- Control parental del router: cortarle internet a un equipo ----------
function Get-Bloqueos {
  $h = (Invoke-Router 'managed_devices.php').Content
  $activado = [regex]::Match($h, 'var\s+jsEnableMD\s*=\s*(true|false)').Groups[1].Value -eq 'true'
  $permitir = [regex]::Match($h, 'var\s+jsAllowAll\s*=\s*(true|false)').Groups[1].Value -ne 'false'
  $ini = $h.IndexOf('id="blocked-devices"')
  $parte = if ($ini -ge 0) { $h.Substring($ini) } else { $h }
  $fin = $parte.IndexOf('</table>')
  if ($fin -gt 0) { $parte = $parte.Substring(0, $fin) }
  $lista = @{}
  foreach ($r in [regex]::Matches($parte, '(?is)<tr[^>]*>(.*?)</tr>')) {
    $fila = $r.Groups[1].Value
    $mac = [regex]::Match((Get-Text $fila), '[0-9A-Fa-f]{2}(:[0-9A-Fa-f]{2}){5}').Value
    $a = [regex]::Match($fila, '(?is)<a\b[^>]*\bid\s*=\s*["''][^"'']*delete[^"'']*["''][^>]*>').Value
    $href = [regex]::Match($a, '(?is)\bhref\s*=\s*["'']([^"'']*)["'']').Groups[1].Value
    if ($mac -and $href) { $lista[$mac.ToUpper()] = $href.Substring($href.IndexOf('=') + 1) }
  }
  [pscustomobject]@{ Activado = $activado; PermitirTodos = $permitir; Bloqueados = $lista }
}

function Invoke-AjaxEquipos($campos) {
  (Invoke-Router 'actionHandler/ajax_managed_devices.php' 'POST' $campos -Referer "$Router/managed_devices.php" -Ajax).Content.Trim()
}

function Get-MacValida([string]$m) {
  $m = $m.Trim().ToUpper() -replace '-', ':'
  if ($m -notmatch '^[0-9A-F]{2}(:[0-9A-F]{2}){5}$') { throw "MAC invalida: $m" }
  $m
}

function Invoke-Bloquear([string]$mac, [string]$nombre) {
  if (-not $script:Csrf) { throw 'No pude obtener el token de seguridad del router; no cambie nada.' }
  $b = Get-Bloqueos
  if (-not $b.PermitirTodos) { throw 'El control parental del router esta en "bloquear a todos". Cambialo desde la pagina del router.' }
  if ($b.Bloqueados.ContainsKey($mac)) { Write-Host "Bloqueado: $mac (ya estaba)"; return }
  if (-not $b.Activado) {
    $r = Invoke-AjaxEquipos ([ordered]@{ set = 'true'; UMDStatus = 'Enabled' })
    if ($r -notmatch 'Enabled') { throw 'El router no quiso activar el control de equipos.' }
  }
  $limpio = ($nombre -replace '[^A-Za-z0-9 _.\-]', '').Trim()
  if (-not $limpio) { $limpio = 'Equipo' }
  if ($limpio.Length -gt 30) { $limpio = $limpio.Substring(0, 30).Trim() }
  $r = Invoke-AjaxEquipos ([ordered]@{ add = 'true'; type = 'Block'; name = $limpio; mac = $mac.ToLower(); block = 'true' })
  if ($r -notmatch 'Success') { throw "El router no acepto el bloqueo ($r)." }
  if (-not (Get-Bloqueos).Bloqueados.ContainsKey($mac)) { throw 'El router dijo que si, pero el equipo no aparece bloqueado.' }
  Write-Host "Bloqueado: $mac"
}

function Invoke-Desbloquear([string]$mac) {
  if (-not $script:Csrf) { throw 'No pude obtener el token de seguridad del router; no cambie nada.' }
  $b = Get-Bloqueos
  if (-not $b.Bloqueados.ContainsKey($mac)) { Write-Host "Desbloqueado: $mac (no estaba bloqueado)"; return }
  $null = Invoke-AjaxEquipos ([ordered]@{ del = $b.Bloqueados[$mac] })
  $d = Get-Bloqueos
  if ($d.Bloqueados.ContainsKey($mac)) { throw 'El router no quiso desbloquearlo.' }
  # si no queda nadie bloqueado, el control de equipos vuelve a quedar apagado como estaba
  if ($d.Bloqueados.Count -eq 0 -and $d.Activado -and $d.PermitirTodos) {
    $null = Invoke-AjaxEquipos ([ordered]@{ set = 'true'; UMDStatus = 'Disabled' })
  }
  Write-Host "Desbloqueado: $mac"
}

function Get-DnsEstado {
  # Avanzado > DNS: si usa DNS propios (on/off) y cuales
  $h = (Invoke-Router 'dns.php' -Referer "$Router/main.php").Content
  $on = $h -match 'state:\s*"on"'
  $ips = @()
  foreach ($i in 0..1) {
    $partes = foreach ($j in 0..3) {
      $m = [regex]::Match($h, 'value="([^"]*)"[^>]*name="dns_servers\[' + $i + '\]\[' + $j + '\]"')
      if ($m.Success) { $m.Groups[1].Value } else { '' }
    }
    if (($partes | Where-Object { $_ -ne '' }).Count -eq 4) { $ips += ($partes -join '.') }
  }
  [pscustomobject]@{ Activado = $on; Servidores = $ips }
}

function Set-Dns([string[]]$ips) {
  # $ips vacio = apagar los DNS propios (vuelve al de Fibertel)
  if (-not $script:Csrf) {
    # esta pagina es un formulario comun: si no hay token en el encabezado, uso el de la cookie (o ninguno) y despues verifico
    try { $c = $script:S.Cookies.GetCookies([uri]$Router)['csrfp_token']; if ($c) { $script:Csrf = $c.Value } } catch {}
  }
  $antes = Get-DnsEstado
  Write-Host ("Antes: DNS propios " + $(if ($antes.Activado) { 'prendidos' } else { 'apagados' }) + " (" + ($antes.Servidores -join ', ') + ")")
  $prender = $ips.Count -gt 0
  $valores = if ($prender) { @('Enabled', 'true', 'on') } else { @('Disabled', 'false', 'off') }
  foreach ($v in $valores) {
    $campos = [ordered]@{ enabled = $v }
    foreach ($i in 0..1) {
      $partes = if ($prender -and $i -lt $ips.Count) { $ips[$i].Split('.') } elseif ($i -lt $antes.Servidores.Count) { $antes.Servidores[$i].Split('.') } else { @('', '', '', '') }
      foreach ($j in 0..3) { $campos["dns_servers[$i][$j]"] = $partes[$j] }
    }
    $campos['save_setting'] = 'Save'
    if ($script:Csrf) { $campos['csrfp_token'] = $script:Csrf }
    $body = ($campos.GetEnumerator() | ForEach-Object { [uri]::EscapeDataString($_.Key) + '=' + [uri]::EscapeDataString([string]$_.Value) }) -join '&'
    $p = @{ Uri = "$Router/dns.php"; Method = 'POST'; WebSession = $script:S; UseBasicParsing = $true; TimeoutSec = 60; UserAgent = $script:UA
            ContentType = 'application/x-www-form-urlencoded'; Body = $body
            Headers = @{ Referer = "$Router/dns.php"; Origin = $Router } }
    if ($script:Csrf) { $p.Headers['X-Csrf-Token'] = $script:Csrf }
    if ($IsPS7) { $p.SkipCertificateCheck = $true }
    try { $null = Invoke-WebRequest @p } catch { Write-Host "  (el router respondio: $($_.Exception.Message))" }
    Start-Sleep -Seconds 3
    $d = Get-DnsEstado
    $ok = if ($prender) { $d.Activado -and (($d.Servidores -join ',') -eq ($ips -join ',')) } else { -not $d.Activado }
    if ($ok) {
      Write-Host ("Listo: DNS propios " + $(if ($d.Activado) { 'prendidos: ' + ($d.Servidores -join ', ') } else { 'apagados (usa el de Fibertel)' }))
      return
    }
  }
  $d = Get-DnsEstado
  Write-Host ("No se pudo cambiar. Ahora: DNS propios " + $(if ($d.Activado) { 'prendidos' } else { 'apagados' }) + " (" + ($d.Servidores -join ', ') + ")")
}

function Get-Seguridad {
  # Solo lectura: junta los ajustes del router que importan para la seguridad. Nada de claves ni nombres de red.
  function Var([string]$h, [string]$nombre) {
    $m = [regex]::Match($h, 'var\s+' + $nombre + '\s*=\s*"?(\w+)"?')
    if ($m.Success) { $m.Groups[1].Value } else { $null }
  }
  function SiNo($v) { if ($v -eq 'true') { $true } elseif ($v -eq 'false') { $false } else { $null } }
  $r = [ordered]@{}
  try {
    $h = (Invoke-Router 'remote_management.php').Content
    $r.acceso_remoto = [ordered]@{ http = SiNo (Var $h 'HTTP'); https = SiNo (Var $h 'HTTPS') }
  } catch { $r.acceso_remoto = $null }
  try {
    $h = (Invoke-Router 'device_discovery.php').Content
    $r.upnp = SiNo (Var $h 'jsEnableUPnP')
  } catch { $r.upnp = $null }
  try { $r.dmz = SiNo (Var (Invoke-Router 'dmz.php').Content 'jsEnableDMZ') } catch { $r.dmz = $null }
  try {
    $h = (Invoke-Router 'port_forwarding.php').Content
    $filas = [regex]::Matches($h, '(?is)<tr[^>]*>(.*?)</tr>') | Where-Object { $_.Groups[1].Value -match '<td' }
    $reglas = @($filas | Where-Object { (Get-Text $_.Groups[1].Value) -notmatch '^(null\s*)+$' -and (Get-Text $_.Groups[1].Value) -ne '' })
    $r.reenvio_puertos = $reglas.Count
  } catch { $r.reenvio_puertos = $null }
  try {
    $h = (Invoke-Router 'firewall_settings_ipv4.php').Content
    $m = [regex]::Match($h, '(?is)name="firewall_level"\s+value="(\w+)"[^>]*?checked')
    $r.firewall = if ($m.Success) { $m.Groups[1].Value } else { $null }
  } catch { $r.firewall = $null }
  try {
    $g = (Invoke-Router 'wireless_network_configuration.php').Content
    $r.wps = SiNo (Var $g 'G_wps_enabled')
    $r.wps_pin = [bool]([regex]::Match($g, 'var\s+G_wps_method\s*=\s*"([^"]*)"').Groups[1].Value -match 'PIN')
  } catch { $r.wps = $null }
  $r.redes = @()
  foreach ($id in 1, 2) {
    try {
      $h = (Invoke-Router "wireless_network_configuration_edit.php?id=$id").Content
      $sec = [regex]::Match($h, '(?is)<select[^>]*id="security"[^>]*>.*?<option\s+value="(\w+)"[^>]*\bselected').Groups[1].Value
      $r.redes += [ordered]@{ banda = $(if ($id -eq 1) { '2,4 GHz' } else { '5 GHz' }); seguridad = $sec
        canal = Get-Sel $h 'auto_channel_number'; ancho = [regex]::Match($h, 'var\s+channel_bandwidth\s*=\s*"([^"]+)"').Groups[1].Value }
    } catch {}
  }
  $r.invitados = @()
  foreach ($id in 3, 4) {
    try {
      $h = (Invoke-Router "wireless_network_configuration_edit_guest.php?id=$id").Content
      $m = [regex]::Match($h, 'state:\s*(true|false)\s*\?')
      if ($m.Success) { $r.invitados += ($m.Groups[1].Value -eq 'true') }
    } catch {}
  }
  try {
    $t = Get-Text (Invoke-Router 'software.php').Content
    $r.version = [regex]::Match($t, 'Software Image Name:\s*(\S+)').Groups[1].Value
  } catch { $r.version = $null }
  'SEGURIDAD ' + (ConvertTo-Json -InputObject $r -Compress -Depth 4)
}

function Get-WifiResumen {
  $g = (Invoke-Router 'wireless_network_configuration.php').Content
  $lines = @()
  $lines += "Band steering (unificar redes): $(Get-Radio $g 'BS')"
  foreach ($id in 1, 2) {
    $h = (Invoke-Router "wireless_network_configuration_edit.php?id=$id").Content
    $banda = if ($id -eq 1) { '2,4 GHz' } else { '5 GHz' }
    $tagN = [regex]::Match($h, '(?is)<input[^>]*id="network_name"[^>]*>').Value
    $nombre = [regex]::Match($tagN, 'value="([^"]*)"').Groups[1].Value
    # El panel marca el ancho y el modo de canal con variables JavaScript, no con el HTML
    $bw = [regex]::Match($h, 'var\s+channel_bandwidth\s*=\s*"([^"]+)"').Groups[1].Value
    if (-not $bw) { $bw = Get-Radio $h 'channel_bandwidth' }
    $auto = [regex]::Match($h, 'var\s+channel_auto\w*\s*=\s*"(\w+)"').Groups[1].Value
    $sel = if ($auto -eq 'true') { 'Automatico' } elseif ($auto -eq 'false') { 'Manual' } else { Get-Radio $h 'channel' }
    $lines += ""
    $lines += "[$banda] $nombre"
    $lines += "  Modo:             $(Get-Sel $h 'wireless_mode')"
    $lines += "  Seleccion canal:  $sel"
    $lines += "  Canal actual:     $(Get-Sel $h 'auto_channel_number')  (manual configurado: $(Get-Sel $h 'channel_number'))"
    $lines += "  Ancho de canal:   $bw"
    $lines += "  Potencia:         $(Get-Sel $h 'tx_power')"
    $lines += "  Seguridad:        $(Get-Sel $h 'security')"
  }
  $lines
}

function Invoke-Respaldo([string[]]$Lista = @(), [string]$Prefijo = 'respaldo') {
  # Con -Lista guarda solo esas paginas (solo lectura, con las claves tapadas igual que el respaldo)
  $dest = Join-Path $Carpeta ($Prefijo + '-' + (Get-Date -Format 'yyyy-MM-dd_HHmm'))
  New-Item -ItemType Directory -Force -Path $dest | Out-Null
  $pages = @(
    'at_a_glance.php', 'connection_status.php', 'sagemcom_network.php', 'local_ip_configuration.php',
    'wireless_network_configuration.php', 'wireless_network_configuration_edit.php?id=1',
    'wireless_network_configuration_edit.php?id=2', 'wireless_network_configuration_edit_guest.php?id=3',
    'wireless_network_configuration_edit_guest.php?id=4', 'mta_Line_Status.php', 'firewall_settings_ipv4.php',
    'firewall_settings_ipv6.php', 'software.php', 'hardware.php', 'wifi.php', 'connected_devices_computers.php',
    'range_extenders.php', 'managed_sites.php', 'managed_services.php', 'managed_devices.php',
    'port_forwarding.php', 'port_triggering.php', 'remote_management.php', 'dmz.php', 'alg.php',
    'device_discovery.php', 'usbStorage.php', 'dynamic_dns.php', 'wifi_mesh.php', 'nat_passthrough.php',
    'mode_configure.php'
  )
  if ($Lista.Count -gt 0) { $pages = $Lista }
  $html = @{}
  foreach ($p in $pages) { try { $html[$p] = (Invoke-Router $p).Content } catch { $html[$p] = "ERROR: $($_.Exception.Message)" } }

  # Juntar todas las claves que aparecen en las paginas para taparlas
  # (solo valores de campos de clave reales; se ignoran palabras comunes del codigo del panel)
  $stop = @('checked', 'radio', 'checkbox', 'true', 'false', 'on', 'off', 'enabled', 'disabled', 'none',
            'password', 'text', 'hidden', 'button', 'submit', 'selected', 'admin')
  $secrets = New-Object 'System.Collections.Generic.HashSet[string]'
  foreach ($v in $html.Values) {
    foreach ($m in [regex]::Matches($v, '(?i)<input\b[^>]*>')) {
      $tag = $m.Value
      $tipo = [regex]::Match($tag, '(?i)type\s*=\s*["'']?(\w+)').Groups[1].Value.ToLower()
      if ($tipo -in @('checkbox', 'radio', 'button', 'submit', 'hidden')) { continue }
      if ($tipo -eq 'password' -or $tag -match '(?i)\b(id|name)\s*=\s*["''][^"'']*(pass|key|psk|secret)[^"'']*["'']') {
        $val = [regex]::Match($tag, '(?i)\bvalue\s*=\s*"([^"]*)"').Groups[1].Value
        if ($val.Length -ge 4 -and $val -notmatch '[<>\s]' -and $stop -notcontains $val.ToLower()) { [void]$secrets.Add($val) }
      }
    }
    # variables JavaScript cuyo nombre termina en password / passphrase / key
    foreach ($m in [regex]::Matches($v, '(?i)\b\w*(password|passphrase|key)\s*=\s*["'']([^"''<>\s]{8,64})["'']')) {
      $val = $m.Groups[2].Value
      if ($stop -notcontains $val.ToLower() -and $val -notmatch '^(WPA|WEP|AES|TKIP)' -and
          $val -notmatch '^[a-z]+(_[a-z0-9]+)+$' -and $val -notmatch '^[a-z]+([A-Z][a-z0-9]+)+$') { [void]$secrets.Add($val) }
    }
    # claves Wi-Fi que el resumen del panel muestra en texto ("Passkey (2.4Ghz): ...")
    foreach ($m in [regex]::Matches($v, '(?is)Passkey[^<]*</span>\s*<span[^>]*>([^<]{4,64})</span>')) {
      [void]$secrets.Add($m.Groups[1].Value.Trim())
    }
  }
  $ordered = @($secrets) | Sort-Object Length -Descending
  foreach ($p in $pages) {
    $t = $html[$p]
    foreach ($s in $ordered) { $t = $t.Replace($s, '[REDACTADO]') }
    $file = ($p -replace '\?id=', '_id') -replace '[^\w.\-]', '_'
    [IO.File]::WriteAllText((Join-Path $dest ($file + '.html')), $t, (New-Object Text.UTF8Encoding($true)))
  }
  if ($Lista.Count -eq 0) {
    $resumen = @("Respaldo del router $(Get-Date -Format 'yyyy-MM-dd HH:mm')", "") + (Get-WifiResumen) + @("", "Dispositivos:") +
               (Get-Dispositivos | Format-Table -AutoSize | Out-String).Split("`n")
    [IO.File]::WriteAllLines((Join-Path $dest 'resumen.txt'), [string[]]$resumen, (New-Object Text.UTF8Encoding($true)))
  }

  # Verificacion: ninguna clave debe quedar en los archivos guardados
  $fugas = 0
  foreach ($f in Get-ChildItem $dest -File) {
    $c = [IO.File]::ReadAllText($f.FullName)
    foreach ($s in $ordered) { if ($c.Contains($s)) { $fugas++ } }
  }
  Write-Host "Respaldo guardado en: $dest  ($($pages.Count) paginas, $($secrets.Count) valores tapados, claves visibles: $fugas)"
}

try {
  Connect-Router
  switch ($Comando) {
    'dispositivos' { Get-Dispositivos | Sort-Object Estado, Conexion | Format-Table -AutoSize }
    'wifi'         { Get-WifiResumen | ForEach-Object { Write-Host $_ } }
    'respaldo'     { Invoke-Respaldo }
    'paginas'      { Invoke-Respaldo -Lista @($Paginas | ForEach-Object { $_ -split ',' } | Where-Object { $_ }) -Prefijo 'paginas' }
    'bloquear'     {
      if (-not $Confirmar) { Write-Host "No bloquee nada. Para cortarle internet de verdad agrega -Confirmar."; break }
      Invoke-Bloquear (Get-MacValida $Mac) $Nombre
    }
    'desbloquear'  { Invoke-Desbloquear (Get-MacValida $Mac) }
    'seguridad'    { Get-Seguridad | Write-Output }
    'dns'          {
      if (-not $Servidores) { $e = Get-DnsEstado; Write-Host ("DNS propios " + $(if ($e.Activado) { 'prendidos' } else { 'apagados' }) + " (" + ($e.Servidores -join ', ') + ")"); break }
      if (-not $Confirmar) { Write-Host 'No cambie nada. Para cambiar el DNS de verdad agrega -Confirmar.'; break }
      if ($Servidores -eq 'apagar') { Set-Dns @(); break }
      $lista = @($Servidores -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ })
      foreach ($x in $lista) { if ($x -notmatch '^(25[0-5]|2[0-4]\d|1?\d?\d)(\.(25[0-5]|2[0-4]\d|1?\d?\d)){3}$') { throw "DNS invalido: $x" } }
      Set-Dns $lista[0..([Math]::Min(1, $lista.Count - 1))]
    }
    'reiniciar'    {
      if (-not $Confirmar) { Write-Host "No reinicie nada. Para reiniciar de verdad agrega -Confirmar (internet se corta ~3-5 min)."; break }
      if (-not $script:Csrf) { throw "No pude obtener el token de seguridad del router; no reinicie nada." }
      $r = Invoke-Router 'actionHandler/ajaxSet_Reset_Restore.php' 'POST' @{ resetInfo = '["btn1","Device","admin"]' } -Referer "$Router/main.php" -Ajax
      Write-Host "Pedido de reinicio enviado. Respuesta del router: $($r.Content)"
      Write-Host "Internet vuelve en unos 3 a 5 minutos."
      $script:Reiniciado = $true
    }
  }
} finally {
  if (-not $script:Reiniciado) { Disconnect-Router }
}
