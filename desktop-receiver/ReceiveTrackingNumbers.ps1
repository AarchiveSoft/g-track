<#
.SYNOPSIS
    Receives tracking numbers from the Tracking Scanner Android app and places them on this PC's desktop.

.DESCRIPTION
    Small HTTP listener for the local network (no install, no admin rights needed to run).
    Every received number is
      * appended to TrackingNumbers.csv on the desktop (semicolon separated, opens in Excel),
      * copied to the clipboard,
      * printed in this window.
    Retries from the phone are de-duplicated by their scan id.

    Endpoints (all require header X-Auth-Token):
      GET  /ping   connection test from the app's settings screen
      POST /scan   JSON: scanId, trackingNumber, carrier, barcodeFormat, rawValue, scannedAt, device

    Windows Firewall must allow inbound TCP on the port once (as administrator), e.g.
      netsh advfirewall firewall add rule name="Tracking Scanner Receiver" dir=in action=allow protocol=TCP localport=8765 profile=private

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\ReceiveTrackingNumbers.ps1
#>
param(
    [int]$Port = 8765,
    # Shared secret the phone must send. Generated and stored on first start if not given.
    [string]$Token = $env:TRACKING_RECEIVER_TOKEN,
    [string]$OutputFile = (Join-Path ([Environment]::GetFolderPath('Desktop')) 'TrackingNumbers.csv'),
    [switch]$NoClipboard
)

Set-StrictMode -Version 2
$ErrorActionPreference = 'Stop'

$MaxRequestBytes = 65536
$ConfigDir = Join-Path $env:APPDATA 'TrackingScannerReceiver'

function Get-OrCreateToken {
    $tokenFile = Join-Path $ConfigDir 'token.txt'
    if (Test-Path $tokenFile) {
        $stored = (Get-Content $tokenFile -Raw).Trim()
        if ($stored) { return $stored }
    }
    New-Item -ItemType Directory -Force -Path $ConfigDir | Out-Null
    $bytes = New-Object byte[] 12
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($bytes)
    $new = -join ($bytes | ForEach-Object { $_.ToString('x2') })
    Set-Content -Path $tokenFile -Value $new -Encoding ASCII
    return $new
}

function Get-LocalAddresses {
    try {
        Get-NetIPAddress -AddressFamily IPv4 -ErrorAction Stop |
            Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
            Select-Object -ExpandProperty IPAddress
    } catch {
        [Net.Dns]::GetHostAddresses([Net.Dns]::GetHostName()) |
            Where-Object { $_.AddressFamily -eq 'InterNetwork' } |
            ForEach-Object { $_.IPAddressToString }
    }
}

function Get-KnownScanIds {
    $ids = New-Object 'System.Collections.Generic.HashSet[string]'
    if (Test-Path $OutputFile) {
        foreach ($row in (Import-Csv -Path $OutputFile -Delimiter ';')) {
            if ($row.PSObject.Properties['ScanId'] -and $row.ScanId) { [void]$ids.Add($row.ScanId) }
        }
    }
    return ,$ids
}

function Find-HeaderEnd([byte[]]$data) {
    for ($i = 0; $i -le $data.Length - 4; $i++) {
        if ($data[$i] -eq 13 -and $data[$i + 1] -eq 10 -and $data[$i + 2] -eq 13 -and $data[$i + 3] -eq 10) { return $i }
    }
    return -1
}

function Read-HttpRequest([Net.Sockets.NetworkStream]$stream) {
    $buffer = New-Object byte[] 8192
    $received = New-Object System.IO.MemoryStream
    $headerEnd = -1
    while ($headerEnd -lt 0) {
        $n = $stream.Read($buffer, 0, $buffer.Length)
        if ($n -le 0) { return $null }
        $received.Write($buffer, 0, $n)
        if ($received.Length -gt $MaxRequestBytes) { throw 'Request too large' }
        $headerEnd = Find-HeaderEnd $received.ToArray()
    }

    $data = $received.ToArray()
    $lines = [Text.Encoding]::ASCII.GetString($data, 0, $headerEnd) -split "`r`n"
    $requestLine = $lines[0].Split(' ')
    $headers = @{}
    foreach ($line in $lines | Select-Object -Skip 1) {
        $idx = $line.IndexOf(':')
        if ($idx -gt 0) { $headers[$line.Substring(0, $idx).Trim().ToLowerInvariant()] = $line.Substring($idx + 1).Trim() }
    }

    $contentLength = 0
    if ($headers.ContainsKey('content-length')) { $contentLength = [int]$headers['content-length'] }
    if ($contentLength -gt $MaxRequestBytes) { throw 'Request too large' }

    $bodyStart = $headerEnd + 4
    while ($received.Length - $bodyStart -lt $contentLength) {
        $n = $stream.Read($buffer, 0, $buffer.Length)
        if ($n -le 0) { throw 'Connection closed before body was complete' }
        $received.Write($buffer, 0, $n)
    }
    $data = $received.ToArray()

    return [pscustomobject]@{
        Method  = $requestLine[0]
        Path    = if ($requestLine.Length -gt 1) { $requestLine[1] } else { '/' }
        Headers = $headers
        Body    = [Text.Encoding]::UTF8.GetString($data, $bodyStart, $contentLength)
    }
}

function Send-JsonResponse([Net.Sockets.NetworkStream]$stream, [int]$status, [string]$reason, $payload) {
    $body = [Text.Encoding]::UTF8.GetBytes(($payload | ConvertTo-Json -Compress))
    $head = "HTTP/1.1 $status $reason`r`nContent-Type: application/json; charset=utf-8`r`nContent-Length: $($body.Length)`r`nConnection: close`r`n`r`n"
    $headBytes = [Text.Encoding]::ASCII.GetBytes($head)
    $stream.Write($headBytes, 0, $headBytes.Length)
    $stream.Write($body, 0, $body.Length)
    $stream.Flush()
}

function Save-ToDatabase($scan) {
    # Hook for the later SQL Anywhere 16 import (route 2 in README.md). Example via ODBC:
    #
    # $conn = New-Object System.Data.Odbc.OdbcConnection(
    #     'Driver={SQL Anywhere 16};Host=dbserver:2638;ServerName=myserver;DatabaseName=mydb;UID=tracking;PWD=...')
    # $conn.Open()
    # try {
    #     $cmd = $conn.CreateCommand()
    #     $cmd.CommandText = 'CALL sp_import_tracking_number(?, ?, ?, ?, ?)'
    #     foreach ($v in @($scan.scanId, $scan.trackingNumber, $scan.carrier, $scan.scannedAt, $scan.device)) {
    #         [void]$cmd.Parameters.Add((New-Object System.Data.Odbc.OdbcParameter('', [string]$v)))
    #     }
    #     [void]$cmd.ExecuteNonQuery()
    # } finally { $conn.Close() }
}

function Receive-Scan($request, $knownIds) {
    try { $scan = $request.Body | ConvertFrom-Json } catch { return @(400, 'Bad Request', @{ status = 'error'; message = 'Invalid JSON' }) }

    $number = [string]$scan.trackingNumber
    # Whitelist keeps the CSV safe from formula injection and garbage.
    if ($number -notmatch '^[A-Za-z0-9]{4,64}$') {
        return @(400, 'Bad Request', @{ status = 'error'; message = 'Invalid tracking number' })
    }

    $scanId = [string]$scan.scanId
    if ($scanId -and $knownIds.Contains($scanId)) {
        Write-Host "  (duplicate delivery of $number ignored)" -ForegroundColor DarkGray
        return @(200, 'OK', @{ status = 'duplicate' })
    }

    $row = [pscustomobject]@{
        ReceivedAt     = (Get-Date).ToString('yyyy-MM-dd HH:mm:ss')
        ScannedAt      = [string]$scan.scannedAt
        TrackingNumber = $number
        Carrier        = [string]$scan.carrier
        Device         = ([string]$scan.device) -replace '[;"=+@\r\n]', ' '
        BarcodeFormat  = [string]$scan.barcodeFormat
        ScanId         = $scanId
    }
    $row | Export-Csv -Path $OutputFile -Delimiter ';' -NoTypeInformation -Append -Encoding UTF8
    if ($scanId) { [void]$knownIds.Add($scanId) }

    if (-not $NoClipboard) {
        try { Set-Clipboard -Value $number } catch { Write-Warning "Clipboard: $($_.Exception.Message)" }
    }
    Save-ToDatabase $scan

    Write-Host ("{0}  {1,-24} {2,-10} from {3}" -f $row.ReceivedAt, $number, $row.Carrier, $row.Device) -ForegroundColor Green
    return @(200, 'OK', @{ status = 'ok' })
}

# --- main --------------------------------------------------------------------------------------

if ([string]::IsNullOrWhiteSpace($Token)) { $Token = Get-OrCreateToken }
$knownIds = Get-KnownScanIds

$listener = New-Object System.Net.Sockets.TcpListener([System.Net.IPAddress]::Any, $Port)
$listener.Start()

Write-Host ''
Write-Host 'Tracking Scanner desktop receiver' -ForegroundColor Cyan
Write-Host "  Enter in the app (Settings > Desktop receiver):"
foreach ($ip in Get-LocalAddresses) { Write-Host "    PC address: $ip" }
Write-Host "    Port:       $Port"
Write-Host "    Token:      $Token"
Write-Host "  Numbers are written to: $OutputFile"
Write-Host '  Press Ctrl+C to stop.'
Write-Host ''

try {
    while ($true) {
        # Poll instead of blocking in AcceptTcpClient so Ctrl+C stays responsive.
        if (-not $listener.Pending()) { Start-Sleep -Milliseconds 200; continue }

        $client = $listener.AcceptTcpClient()
        try {
            $client.ReceiveTimeout = 5000
            $client.SendTimeout = 5000
            $stream = $client.GetStream()
            $request = Read-HttpRequest $stream
            if ($null -eq $request) { continue }

            if ($request.Headers['x-auth-token'] -ne $Token) {
                Write-Host "  rejected request from $($client.Client.RemoteEndPoint): wrong token" -ForegroundColor Yellow
                Send-JsonResponse $stream 401 'Unauthorized' @{ status = 'error'; message = 'Invalid token' }
            } elseif ($request.Method -eq 'GET' -and $request.Path -eq '/ping') {
                Write-Host "  connection test from $($client.Client.RemoteEndPoint)" -ForegroundColor DarkGray
                Send-JsonResponse $stream 200 'OK' @{ status = 'ok' }
            } elseif ($request.Method -eq 'POST' -and $request.Path -eq '/scan') {
                $result = Receive-Scan $request $knownIds
                Send-JsonResponse $stream $result[0] $result[1] $result[2]
            } else {
                Send-JsonResponse $stream 404 'Not Found' @{ status = 'error'; message = 'Unknown endpoint' }
            }
        } catch {
            Write-Warning "Request failed: $($_.Exception.Message)"
        } finally {
            $client.Close()
        }
    }
} finally {
    $listener.Stop()
    Write-Host 'Receiver stopped.'
}
