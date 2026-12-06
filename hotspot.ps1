# MydirAdmin - start / stop Windows Mobile Hotspot (tethering)
# Use Windows PowerShell (powershell.exe), not PowerShell 7.
#   -File hotspot.ps1         启动热点
#   -File hotspot.ps1 -Stop   关闭热点
param(
    [switch]$Stop
)
$ErrorActionPreference = 'Stop'

# Windows 7 has no WinRT tethering API. Its hosted network must be supported
# by the wireless adapter and its driver; netsh must run as administrator.
if ([Environment]::OSVersion.Version.Major -eq 6 -and [Environment]::OSVersion.Version.Minor -eq 1) {
  if ($Stop) {
    & netsh wlan stop hostednetwork
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    Write-Output 'HOTSPOT_OFF'
    exit 0
  }

  $configPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'data\hotspot.txt'
  if (Test-Path $configPath) {
    $config = @(Get-Content $configPath)
    $ssid = $config[0]
    $key = $config[1]
  } else {
    $ssid = 'MydirAdmin'
    $key = [Guid]::NewGuid().ToString('N').Substring(0, 16)
    $directory = Split-Path -Parent $configPath
    if (-not (Test-Path $directory)) { $null = New-Item -ItemType Directory -Path $directory }
    @($ssid, $key) | Set-Content -Path $configPath -Encoding ASCII
  }
  if ([string]::IsNullOrEmpty($ssid) -or $ssid.Trim().Length -eq 0 -or $ssid.Length -gt 32 -or $key.Length -lt 8 -or $key.Length -gt 63) {
    Write-Output 'INVALID_HOTSPOT_CONFIG'
    exit 1
  }
  Write-Output ("SSID: " + $ssid)
  Write-Output ("Password: " + $key)
  & netsh wlan set hostednetwork mode=allow "ssid=$ssid" "key=$key" keyUsage=persistent
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  & netsh wlan start hostednetwork
  if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
  Write-Output 'HOTSPOT_ON'
  Write-Output 'Windows 7: enable Internet Connection Sharing on the upstream adapter and select the hosted network adapter.'
  Write-Output 'ICS normally provides the hotspot IP and DHCP; without it clients may not obtain an address.'
  exit 0
}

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
