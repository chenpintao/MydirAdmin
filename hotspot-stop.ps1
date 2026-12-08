# MydirAdmin - stop Windows Mobile Hotspot / hosted network
# Compatible with Windows 7 (Windows PowerShell 2.0) and Windows 8/10/11.
# Prefer stop-hotspot.bat, which sets the execution policy for you:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File hotspot-stop.ps1
# Exit codes: 0 = hotspot is off, 1 = failed, 2 = administrator privileges required.
param(
    [switch]$Elevated
)

# Do not stop on non-terminating errors: netsh reports "not started" as an
# error on some systems and we still need to inspect the result.
$ErrorActionPreference = 'Continue'
$scriptPath = $MyInvocation.MyCommand.Path

function Say([string]$text) {
    Write-Output $text
}

# ---- administrator check (netsh wlan stop hostednetwork requires elevation) ----
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = New-Object Security.Principal.WindowsPrincipal($identity)
$isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)

if (-not $isAdmin) {
    if ($Elevated) {
        Say 'HOTSPOT_STOP_FAILED administrator privileges are required'
        exit 2
    }
    try {
        # Windows 7 + PowerShell 2.0: -Verb RunAs / -PassThru are supported.
        $arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + $scriptPath + '" -Elevated'
        $child = Start-Process -FilePath 'powershell.exe' -ArgumentList $arguments -Verb RunAs -Wait -PassThru
        exit $child.ExitCode
    } catch {
        Say 'HOTSPOT_STOP_FAILED administrator privileges are required'
        exit 2
    }
}

# ---- Windows 10/11: WinRT tethering API ----
# NetworkOperatorTetheringManager does not exist on Windows 7/8/8.1, so it is
# only touched on 10+ and wrapped in try/catch for stripped-down systems.
$version = [Environment]::OSVersion.Version
$manager = $null
$mobileState = 'unknown'

if ($version.Major -ge 10) {
    try {
        $null = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager, Windows.Networking.NetworkOperators, ContentType=WindowsRuntime]
        $null = [Windows.Networking.Connectivity.NetworkInformation, Windows.Networking.Connectivity, ContentType=WindowsRuntime]
        $profile = [Windows.Networking.Connectivity.NetworkInformation]::GetInternetConnectionProfile()
        if ($profile) {
            $manager = [Windows.Networking.NetworkOperators.NetworkOperatorTetheringManager]::CreateFromConnectionProfile($profile)
            $mobileState = $manager.TetheringOperationalState.ToString()
            if ($mobileState -eq 'On') {
                $null = $manager.StopTetheringAsync()
                for ($i = 0; $i -lt 10; $i++) {
                    Start-Sleep -Seconds 1
                    $mobileState = $manager.TetheringOperationalState.ToString()
                    if ($mobileState -eq 'Off') { break }
                }
            }
        }
    } catch {
        $manager = $null
        $mobileState = 'unknown'
    }
}

# ---- Windows 7 hosted network, and fallback for every version ----
# When the WLAN AutoConfig service is not running no hotspot can be active,
# so skipping netsh avoids a misleading failure on machines without Wi-Fi.
$service = Get-Service -Name 'wlansvc' -ErrorAction SilentlyContinue
$serviceRunning = ($service -ne $null -and
                   $service.Status -eq [System.ServiceProcess.ServiceControllerStatus]::Running)

if ($serviceRunning) {
    $netshOutput = & netsh wlan stop hostednetwork 2>&1
    $netshCode = $LASTEXITCODE
    $netshText = (($netshOutput | Out-String).Trim())
} else {
    $netshCode = 0
    $netshText = ''
}

if ($version.Major -ge 10 -and (($serviceRunning -and $mobileState -ne 'Off') -or
                               ($manager -ne $null -and $mobileState -ne 'Off'))) {
    Say ('HOTSPOT_STOP_FAILED mobile hotspot state: ' + $mobileState)
    exit 1
}
if ($netshCode -eq 0) {
    Say 'HOTSPOT_OFF'
    exit 0
}

if ($netshText -eq '') { $netshText = 'netsh failed with exit code ' + $netshCode }
Say ('HOTSPOT_STOP_FAILED ' + $netshText)
exit 1
