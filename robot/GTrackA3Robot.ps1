<#
  G-Track A3 robot: types Galaxus orders into A3 on VFS-01.

  Runs in the session of the Windows user gtrack.a3, which signs in automatically on the console of
  VFS-01 and stays signed in (started by the scheduled task "G-Track A3-Roboter" at sign-in).
  It asks G-Track (on VRD-01) for work every few seconds. G-Track hands it one order with the exact
  keystrokes (built in desktop/gtrack/a3entry.py, following Alex's GambioToA3.ps1). The robot opens
  the Galaxus address in A3, types, saves with Ctrl+S, closes the order with Ctrl+W (an open order
  stays locked for everyone else), closes A3 and reports back. G-Track then reads
  the order from the A3 database, compares it with the Galaxus order and emails the result.

  The robot itself decides nothing about the order. It only makes sure it types into A3:
  - A3 is started fresh for every order, and closed again afterwards;
  - it types only while an A3 window is in front, and stops at once if anything else comes to the
    front (nothing is saved then);
  - Caps Lock is switched off while typing;
  - every keystroke is written to the log with the window it went to:
    %LOCALAPPDATA%\G-Track-Robot\robot.log

  Settings: robot.json next to this script (see robot.example.json):
    server  G-Track's address, e.g. http://vrd-01.graphicart.ch:8765
    token   a3_robot_token from G-Track's config.json on VRD-01 (secret!)
    a3Exe   A3 program, default D:\a3\lib\a3.exe

  Test switches:
    -JobFile job.json  type this job instead of asking G-Track (nothing is reported)
    -NoSave            type everything except Ctrl+S / Ctrl+W, leave A3 open (to watch and compare)
    -DryRun            don't start A3 and don't type, only log what would be typed
    -Once              handle one job and stop

  PowerShell 5.1 (built into Windows). Start:
    powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File GTrackA3Robot.ps1
#>
[CmdletBinding()]
param(
    [string]$ConfigPath = '',
    [string]$JobFile = '',
    [switch]$NoSave,
    [switch]$DryRun,
    [switch]$Once
)

$ErrorActionPreference = 'Stop'
$Version = '1.0'
# $PSScriptRoot isn't available in parameter defaults on every Windows PowerShell: default set here.
if (-not $ConfigPath) { $ConfigPath = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'robot.json' }

# ---------------- settings ----------------
$settings = @{ server = ''; token = ''; a3Exe = 'D:\a3\lib\a3.exe'; logDir = (Join-Path $env:LOCALAPPDATA 'G-Track-Robot') }
if (Test-Path -LiteralPath $ConfigPath) {
    $json = Get-Content -LiteralPath $ConfigPath -Raw -Encoding UTF8 | ConvertFrom-Json
    foreach ($p in $json.PSObject.Properties) { if ($p.Value) { $settings[$p.Name] = [string]$p.Value } }
}
elseif (-not $JobFile) {
    throw "Settings file $ConfigPath not found (copy robot.example.json to robot.json and fill it in)."
}
$Server = $settings.server.TrimEnd('/')
$LogDir = $settings.logDir
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null
$LogFile = Join-Path $LogDir 'robot.log'

# Timings (ms)
$KeyPauseMin   = 40      # after every keystroke (Alex: 40)
$WindowWaitMax = 90000   # A3 start until its address window is in front
$AfterWindow   = 3500    # address window shown -> ready for F6 (Alex: 3500)
$CloseWait     = 15000   # A3 closing by itself before it is ended

Add-Type -AssemblyName System.Windows.Forms
Add-Type @'
using System;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
namespace GTrackRobot {
  public static class Win {
    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint pid);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int cmd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool AllowSetForegroundWindow(int pid);
    [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, uint flags, UIntPtr extra);
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] static extern int GetWindowText(IntPtr hWnd, StringBuilder s, int n);
    delegate bool EnumProc(IntPtr hWnd, IntPtr lParam);
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc cb, IntPtr lParam);

    public static string Title(IntPtr h) { var s = new StringBuilder(512); GetWindowText(h, s, 512); return s.ToString(); }
    public static uint Pid(IntPtr h) { uint p; GetWindowThreadProcessId(h, out p); return p; }
    public static uint ForegroundPid() { return Pid(GetForegroundWindow()); }
    public static string ForegroundTitle() { return Title(GetForegroundWindow()); }

    // Visible top-level windows: "hwnd|pid|title"
    public static List<string> Windows() {
      var list = new List<string>();
      EnumWindows((h, l) => { if (IsWindowVisible(h)) { list.Add(h.ToInt64() + "|" + Pid(h) + "|" + Title(h)); } return true; }, IntPtr.Zero);
      return list;
    }

    // Windows only lets a program bring another window to the front after a key press: a short Alt does that.
    public static bool Activate(IntPtr h) {
      if (IsIconic(h)) { ShowWindow(h, 9); }
      keybd_event(0x12, 0, 0, UIntPtr.Zero);
      keybd_event(0x12, 0, 2, UIntPtr.Zero);
      return SetForegroundWindow(h);
    }
  }
}
'@

# ---------------- helpers ----------------
function Write-Log([string]$Text) {
    try {
        if ((Test-Path -LiteralPath $LogFile) -and (Get-Item -LiteralPath $LogFile).Length -gt 5MB) {
            Move-Item -LiteralPath $LogFile -Destination "$LogFile.1" -Force
        }
        Add-Content -LiteralPath $LogFile -Value ('{0}  {1}' -f (Get-Date).ToString('yyyy-MM-dd HH:mm:ss.fff'), $Text) -Encoding UTF8
    } catch { }
    Write-Verbose $Text
}

$MySession = (Get-Process -Id $PID).SessionId

function Get-A3Processes {
    @(Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.ProcessName -like 'a3*' -and $_.SessionId -eq $MySession })
}

function Test-A3Foreground {
    $fg = [GTrackRobot.Win]::ForegroundPid()
    $ids = @(Get-A3Processes | ForEach-Object { [uint32]$_.Id })
    return ($ids -contains $fg)
}

function Close-A3 {
    $running = Get-A3Processes
    if (-not $running.Count) { return }
    Write-Log "Closing A3 ($($running.Count) process(es))"
    foreach ($p in $running) { try { [void]$p.CloseMainWindow() } catch { } }
    $until = (Get-Date).AddMilliseconds($CloseWait)
    while ((Get-A3Processes).Count -and (Get-Date) -lt $until) { Start-Sleep -Milliseconds 500 }
    foreach ($p in Get-A3Processes) {
        Write-Log "A3 process $($p.Id) did not close by itself, ending it"
        try { Stop-Process -Id $p.Id -Force } catch { }
    }
}

function Find-A3Window([string]$TitlePart) {
    $ids = @(Get-A3Processes | ForEach-Object { [string]$_.Id })
    foreach ($w in [GTrackRobot.Win]::Windows()) {
        $parts = $w.Split('|', 3)
        if ($ids -contains $parts[1] -and $parts[2] -like "*$TitlePart*") { return [IntPtr][long]$parts[0] }
    }
    return [IntPtr]::Zero
}

function Disable-Caps {
    if ([System.Windows.Forms.Control]::IsKeyLocked([System.Windows.Forms.Keys]::CapsLock)) {
        [System.Windows.Forms.SendKeys]::SendWait('{CAPSLOCK}'); Start-Sleep -Milliseconds 100
        Write-Log 'Caps Lock was on, switched off'
    }
}

# ---------------- one job ----------------
function Invoke-A3Job($Job) {
    Write-Log "=== Job $($Job.id): Galaxus order $($Job.orderId), $(@($Job.steps).Count) steps$(if ($NoSave) { ' (-NoSave)' })$(if ($DryRun) { ' (-DryRun)' })"
    if ($DryRun) {
        foreach ($s in $Job.steps) { Write-Log ("  would type {0,-28} ({1}){2}" -f $s.keys, $s.label, $(if ($s.save) { ' [save]' })) }
        return @{ ok = $false; message = 'Probelauf (-DryRun), nichts getippt' }
    }
    if (-not (Test-Path -LiteralPath $settings.a3Exe)) { throw "A3 not found: $($settings.a3Exe)" }

    Close-A3   # always start from a fresh A3
    Disable-Caps
    [void][GTrackRobot.Win]::AllowSetForegroundWindow(-1)
    Write-Log "Starting A3: $($Job.url)"
    & $settings.a3Exe "`"$($Job.url)`""

    # Wait for the address window and bring it to the front.
    $start = Get-Date
    $hwnd = [IntPtr]::Zero
    do {
        Start-Sleep -Milliseconds 500
        $hwnd = Find-A3Window $Job.windowTitle
    } until ($hwnd -ne [IntPtr]::Zero -or ((Get-Date) - $start).TotalMilliseconds -gt $WindowWaitMax)
    if ($hwnd -eq [IntPtr]::Zero) {
        $seen = (Get-A3Processes | ForEach-Object { $_.MainWindowTitle }) -join ' / '
        throw "A3 window '$($Job.windowTitle)' did not appear within $($WindowWaitMax / 1000) s (A3 windows: $seen)"
    }
    Write-Log "A3 window found after $([int]((Get-Date) - $start).TotalSeconds) s: '$([GTrackRobot.Win]::Title($hwnd))'"
    Start-Sleep -Milliseconds $AfterWindow
    [void][GTrackRobot.Win]::Activate($hwnd)
    Start-Sleep -Milliseconds 500
    if (-not (Test-A3Foreground)) {
        throw "A3 is not in front (front: '$([GTrackRobot.Win]::ForegroundTitle())'). Nothing was typed."
    }

    $i = 0
    foreach ($s in $Job.steps) {
        $i++
        $pause = [Math]::Max($KeyPauseMin, [int]$s.pause)
        if ($s.save -and $NoSave) { Write-Log "  step $i skipped: $($s.label) (-NoSave)"; continue }
        if (-not $s.keys) { Start-Sleep -Milliseconds $pause; continue }
        if ([GTrackRobot.Win]::GetForegroundWindow() -eq [IntPtr]::Zero) {
            throw "Stopped at step $i ($($s.label)): no window in front (screen locked?). Not saved."
        }
        if (-not (Test-A3Foreground)) {
            throw "Stopped at step $i ($($s.label)): '$([GTrackRobot.Win]::ForegroundTitle())' came to the front. Not saved."
        }
        Write-Log ("  step {0,3} {1,-28} -> '{2}'  ({3})" -f $i, $s.keys, [GTrackRobot.Win]::ForegroundTitle(), $s.label)
        [System.Windows.Forms.SendKeys]::SendWait([string]$s.keys)
        Start-Sleep -Milliseconds $pause
    }
    Write-Log "Typed. Front window now: '$([GTrackRobot.Win]::ForegroundTitle())'"
    if ($NoSave) {
        return @{ ok = $false; message = 'Test ohne Speichern (-NoSave), A3 bleibt offen' }
    }
    Start-Sleep -Milliseconds 2000
    Close-A3
    return @{ ok = $true; message = 'getippt und gespeichert' }
}

# ---------------- talking to G-Track ----------------
[System.Net.WebRequest]::DefaultWebProxy = New-Object System.Net.WebProxy   # internal address: no proxy

function Invoke-GTrack([string]$Method, [string]$Path, $Body = $null) {
    $request = @{ Method = $Method; Uri = "$Server$Path"; Headers = @{ 'X-Auth-Token' = $settings.token }; TimeoutSec = 30; UseBasicParsing = $true }
    if ($null -ne $Body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = [Text.Encoding]::UTF8.GetBytes(($Body | ConvertTo-Json -Compress))
    }
    Invoke-RestMethod @request
}

function Send-Result($Job, $Result) {
    for ($try = 1; $try -le 6; $try++) {
        try {
            [void](Invoke-GTrack 'POST' '/robot/result' @{ id = $Job.id; ok = [bool]$Result.ok; message = [string]$Result.message })
            Write-Log "Reported to G-Track: ok=$($Result.ok) $($Result.message)"
            return
        }
        catch {
            Write-Log "Report failed (try $try): $($_.Exception.Message)"
            Start-Sleep -Seconds 10
        }
    }
}

function Invoke-Safely($Job) {
    try { return Invoke-A3Job $Job }
    catch {
        $msg = $_.Exception.Message
        Write-Log "FAILED: $msg"
        if (-not $NoSave) { try { Close-A3 } catch { } }   # closing without saving: what was typed is dropped
        return @{ ok = $false; message = $msg }
    }
}

# ---------------- main ----------------
$mutex = New-Object System.Threading.Mutex($false, 'Local\GTrackA3Robot')
if (-not $mutex.WaitOne(0)) { Write-Log 'Another robot is already running in this session, exiting.'; return }
try {
    Write-Log "Robot $Version started (user $env:USERNAME, session $MySession, server $Server)"
    # A screensaver with password would lock the session and stop the typing: switch it off for this user.
    try { Set-ItemProperty -Path 'HKCU:\Control Panel\Desktop' -Name ScreenSaveActive -Value '0' } catch { }
    if ($JobFile) {
        $job = Get-Content -LiteralPath $JobFile -Raw -Encoding UTF8 | ConvertFrom-Json
        $result = Invoke-Safely $job
        Write-Log "Test job done: ok=$($result.ok) $($result.message)"
        Write-Output $result
        return
    }
    if (-not $Server -or -not $settings.token) { throw "server and token must be set in $ConfigPath" }
    $poll = 20
    $failures = 0
    while ($true) {
        try {
            $answer = Invoke-GTrack 'GET' '/robot/job'
            if ($failures) { Write-Log 'G-Track reachable again' }
            $failures = 0
            if ($answer.pollSeconds) { $poll = [int]$answer.pollSeconds }
            if ($answer.job) {
                $result = Invoke-Safely $answer.job
                Send-Result $answer.job $result
                if ($Once) { break }
                continue   # ask again at once: more orders may be waiting
            }
            if ($Once) { Write-Log 'No job waiting.'; break }
        }
        catch {
            $failures++
            if ($failures -eq 1 -or $failures % 30 -eq 0) { Write-Log "G-Track not reachable ($failures): $($_.Exception.Message)" }
        }
        Start-Sleep -Seconds $poll
    }
}
finally {
    $mutex.ReleaseMutex()
    Write-Log 'Robot stopped'
}
