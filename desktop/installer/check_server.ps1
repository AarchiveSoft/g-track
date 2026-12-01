<#
  Checks an installed G-Track server without a phone: run it on the server in an admin PowerShell.
  It talks to the server like the app does: connection, order list, assign, undo, status.

  Only for servers in test mode. It stops unless the database test mode is on (db_dry_run), so nothing
  is written to the ERP, and it only sends emails in mail test mode.
  One made-up Post number is left queued, so one test email goes out at the next send time.

    powershell -ExecutionPolicy Bypass -File check_server.ps1 [-Location 1]
#>
param(
    [string]$Url = 'http://localhost:8765',
    [string]$Location = '1',
    [string]$Token
)

$ErrorActionPreference = 'Stop'

if (-not $Token) {
    $Token = (Get-Content 'C:\ProgramData\G-Track\config.json' -Raw -Encoding UTF8 | ConvertFrom-Json).token
}
$headers = @{ 'X-Auth-Token' = $Token }

function Get-Api($path) {
    Invoke-RestMethod "$Url$path" -Headers $headers
}

function Post-Api($path, $body) {
    Invoke-RestMethod "$Url$path" -Method Post -Headers $headers -ContentType 'application/json; charset=utf-8' `
        -Body ($body | ConvertTo-Json -Depth 5)
}

function New-PostNumber {
    # Made up: the right format for a Post number, but no real parcel.
    $digits = -join (1..14 | ForEach-Object { Get-Random -Minimum 0 -Maximum 10 })
    "9937$digits"
}

function Show-Result($ok, $text) {
    if ($ok) { Write-Host "OK    $text" -ForegroundColor Green }
    else { Write-Host "FAIL  $text" -ForegroundColor Red; $script:failed = $true }
}

$failed = $false

$ping = Get-Api '/ping'
Show-Result $true 'Server answers, token accepted'
if (-not $ping.dryRun) {
    Write-Host 'STOP  db_dry_run is off. This check only runs in the database test mode.' -ForegroundColor Red
    exit 1
}
$mailOn = [bool]$ping.mail.enabled
if ($mailOn -and -not $ping.mail.testMode) {
    Write-Host 'STOP  Emails are live. This check only runs in mail test mode.' -ForegroundColor Red
    exit 1
}
Write-Host "      Database test mode on. Emails: $(if ($mailOn) { 'test mode' } else { 'off' })"

$number = New-PostNumber
$orders = @((Get-Api "/orders?location=$Location&trackingNumber=$number").orders)
Show-Result ($orders.Count -gt 0) "Orders from the ERP for location ${Location}: $($orders.Count)"
if ($orders.Count -eq 0) { exit 1 }

if ($mailOn) {
    $possible = @($orders | Where-Object { $_.mail.possible }).Count
    Write-Host "      Email possible for $possible of $($orders.Count) orders"
    $order = @($orders | Where-Object { $_.mail.possible })[0]
    if (-not $order) { $order = $orders[0] }
} else {
    $order = $orders[0]
}
$item = @{ orderNumber = [string]$order.orderNumber; trackingNumber = $number; addressId = [string]$order.addressId }

$assigned = Post-Api '/assign' ($item + @{ notify = $mailOn })
Show-Result ($assigned.status -eq 'dry_run') "Assign to order $($order.orderNumber): only simulated, ERP unchanged"
if ($mailOn) {
    Show-Result ($assigned.mail.status -eq 'pending') "Email queued for $($assigned.mail.sendAt)"
}

$check = Post-Api '/check' @{ items = @(@{ orderNumber = $item.orderNumber; trackingNumber = $number }) }
Show-Result ($check.results.Count -eq 1) "Status check answers (ERP: $($check.results[0].status))"

$undone = Post-Api '/unassign' $item
Show-Result ($undone.status -in 'not_assigned', 'dry_run') 'Undo answers'
if ($mailOn) {
    Show-Result ($undone.mail.status -eq 'cancelled') 'Undo stopped the email'

    # This one stays queued, to test real sending through the mail relay.
    $item.trackingNumber = New-PostNumber
    $queued = Post-Api '/assign' ($item + @{ notify = $true })
    Show-Result ($queued.mail.status -eq 'pending') "Test email stays queued: goes out at $($queued.mail.sendAt)"
}

Write-Host ''
if ($failed) { Write-Host 'Something failed: see the lines above.' -ForegroundColor Red; exit 1 }
Write-Host 'All good.' -ForegroundColor Green
