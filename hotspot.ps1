# MydirAdmin - start / stop Windows Mobile Hotspot (tethering)
# Must be run with Windows PowerShell 5.1 (powershell.exe), not PowerShell 7.
#   -File hotspot.ps1         启动热点
#   -File hotspot.ps1 -Stop   关闭热点
param(
    [switch]$Stop
)
$ErrorActionPreference = 'Stop'

$null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime]
$null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]

$profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
if (-not $profile) {
  Write-Output 'NO_INTERNET_PROFILE'
  exit 1
}

$mgr = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
$state = $mgr.TetheringOperationalState.ToString()
Write-Output ("STATE " + $state)

if ($Stop) {
  if ($state -ne 'On') {
    Write-Output 'HOTSPOT_ALREADY_OFF'
    exit 0
  }
  $null = $mgr.StopTetheringAsync()
  for ($i = 0; $i -lt 10; $i++) {
    Start-Sleep -Seconds 1
    $now = $mgr.TetheringOperationalState.ToString()
    if ($now -ne 'On') {
      Write-Output ('HOTSPOT_OFF ' + $now)
      exit 0
    }
  }
  Write-Output 'HOTSPOT_STOP_TIMEOUT'
  exit 1
}

if ($state -eq 'On') {
  Write-Output 'HOTSPOT_ALREADY_ON'
  exit 0
}

$null = $mgr.StartTetheringAsync()
for ($i = 0; $i -lt 15; $i++) {
  Start-Sleep -Seconds 1
  $ip = Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_.IPAddress -like '192.168.137.*' } |
        Select-Object -First 1
  if ($ip) {
    Write-Output ("HOTSPOT_ON " + $ip.IPAddress)
    exit 0
  }
}
Write-Output 'HOTSPOT_TIMEOUT'
exit 1
