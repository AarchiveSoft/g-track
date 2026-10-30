<#
  Registers (or with -Remove: removes) the scheduled task that keeps G-Track running.
  Called by the installer and uninstaller; needs admin rights.

  The task runs "GTrack.exe --background" as SYSTEM:
    - at boot, so the server works before anyone signs in
    - every 5 minutes, which restarts it if it ever stops; a start while G-Track is already
      running (in the background or as the open window) exits at once.
#>
param(
    [string]$Exe,
    [switch]$Remove
)

$ErrorActionPreference = 'Stop'
$name = 'G-Track'

$existing = Get-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
if ($existing) {
    Stop-ScheduledTask -TaskName $name -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $name -Confirm:$false
}
if ($Remove) { return }

if (-not $Exe -or -not (Test-Path $Exe)) { throw "GTrack.exe not found: $Exe" }

$action = New-ScheduledTaskAction -Execute $Exe -Argument '--background' -WorkingDirectory (Split-Path $Exe)
$atBoot = New-ScheduledTaskTrigger -AtStartup
$every5Minutes = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Minutes 5)
$principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
# Tasks run at "below normal" priority by default; the receiver answers phones, so normal.
$settings.Priority = 5

Register-ScheduledTask -TaskName $name -Action $action -Trigger @($atBoot, $every5Minutes) `
    -Principal $principal -Settings $settings `
    -Description 'G-Track Desktop: receives tracking numbers from the G-Track app, also when nobody is signed in.' | Out-Null
Start-ScheduledTask -TaskName $name
