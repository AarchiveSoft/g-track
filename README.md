# Tracking Scanner

Android app that scans parcel-label barcodes with the phone camera and hands the tracking number on.
Current targets (interim, until the SQL Anywhere 16 import is decided):

1. **Desktop**: the number lands in `TrackingNumbers.csv` on the user's PC desktop and on its clipboard.
2. **Email** (fallback): if the PC can't be reached, the number is emailed via SMTP.

```
 Phone                                                   PC / mail
 ┌───────────────────────────────────────────┐
 │ CameraX ─► ML Kit ─► TrackingNumberParser │
 │                 │ (confirm card)          │
 │                 ▼                         │
 │   Room DB "scans" (outbox + history)      │
 │                 │ WorkManager             │
 │                 ▼                         │
 │   DeliveryCoordinator ── tries in order:  │
 │     1. SqlAnywhereChannel  (stub, off)    │──► SQL Anywhere 16 (later)
 │     2. DesktopReceiverChannel             │──► ReceiveTrackingNumbers.ps1 ─► Desktop\TrackingNumbers.csv
 │     3. EmailChannel (SMTP)                │──► mailbox, subject "[TRACKING] <number>"
 └───────────────────────────────────────────┘
```

Scans are stored on the phone first, so nothing is lost while offline. Pending scans are retried in the
background (exponential backoff, up to 8 attempts), and the History tab can send any scan again or
share it by hand.

## Project layout

| Path | Purpose |
|---|---|
| `app/src/main/java/.../scan/` | ML Kit analyzer, `TrackingNumberParser` (normalization + carrier guess) |
| `app/src/main/java/.../data/` | Room entity/DAO, `ScanRepository` |
| `app/src/main/java/.../delivery/` | `DeliveryChannel` interface, desktop/email/SQL Anywhere channels, coordinator, worker |
| `app/src/main/java/.../settings/` | DataStore-backed settings |
| `app/src/main/java/.../ui/` | Compose screens: Scan, History, Settings |
| `desktop-receiver/` | PowerShell receiver for the PC (no install needed) |
| `docs/sqlanywhere16-sketch.sql` | Draft table/procedure/web service for the DB import |

## Building the app

Requirements: **Android Studio** (Ladybug 2024.2 or newer). It brings the Android SDK and JDK 17.

1. In Android Studio choose *File › Open* and select this folder. Gradle sync downloads everything else.
2. Connect a phone (USB debugging on) and press *Run*.

From the command line, once the SDK is installed (`local.properties` with `sdk.dir=...`, which Studio creates):

```bash
./gradlew assembleDebug
```

```bash
./gradlew testDebugUnitTest
```

Min Android version: 8.0 (API 26).

## Desktop receiver setup (on the user's PC)

1. Copy the `desktop-receiver` folder to the PC and double-click `Start-Receiver.cmd`.
   On first start it generates a token (stored in `%APPDATA%\TrackingScannerReceiver\token.txt`) and prints
   the PC's IP address(es), port and token.
2. Allow the port through Windows Firewall **once, as administrator**:
   ```bash
   netsh advfirewall firewall add rule name="Tracking Scanner Receiver" dir=in action=allow protocol=TCP localport=8765 profile=private
   ```
3. In the app: *Settings › Desktop receiver*, enter the IP address, port and token, then tap *Test connection*.

The phone and PC must be on the same network. Received numbers go to `Desktop\TrackingNumbers.csv`
(semicolon-separated, opens in Excel) and to the clipboard. Duplicate deliveries are ignored.
To start the receiver automatically, put a shortcut to `Start-Receiver.cmd` into `shell:startup`.

## Email fallback setup

In *Settings › Email*, enter the SMTP server, port and security mode, the login, and the recipient,
then tap *Send test email*. Typical values:

| Provider | Server | Port | Security |
|---|---|---|---|
| Microsoft 365 | smtp.office365.com | 587 | STARTTLS (SMTP AUTH must be enabled for the mailbox) |
| Gmail | smtp.gmail.com | 587 | STARTTLS (needs an app password) |
| Own mail server | … | 587 / 465 | STARTTLS / SSL |

## SQL Anywhere 16: options for the final import

The groundwork for this is in place: `SqlAnywhereChannel` sits first in the delivery chain and is
disabled for now, every scan carries a UUID so imports can be idempotent, and the receiver script
has a `Save-ToDatabase` hook. Possible routes:

1. **SQL Anywhere HTTP web service** *(no middleware)*. Start the DB server with `-xs http(port=…)`
   and `CREATE SERVICE` calls a stored procedure (draft in `docs/`). Implement `SqlAnywhereChannel`
   as an HTTP POST, similar to `DesktopReceiverChannel`. Needs the DB server reachable from the phones,
   ideally with HTTPS (`-xs https`).
2. **Via a PC/server-side service** *(simplest for the app)*. The desktop receiver, or a central
   variant of it, inserts through ODBC (`Driver={SQL Anywhere 16}`). Fill in `Save-ToDatabase` in the
   script; the app needs no change.
3. **Mail ingestion.** A server job reads the `[TRACKING]` mails and imports them. This works with the
   current app unchanged, but it's the least robust route.
4. **Direct JDBC/ODBC from Android.** Not recommended: there is no supported Android driver, and it
   exposes DB credentials and the DB port to phones.

## Known gaps / TODO before production

- The receiver uses plain HTTP and a shared token on the LAN. Move to HTTPS with certificate pinning, or a VPN.
- The SMTP password is stored in app-private DataStore, not encrypted. Move it to Keystore-backed storage.
- The PC is configured by IP address. Consider mDNS/NSD discovery or a fixed hostname.
- The carrier detection is a heuristic. Extend `TrackingNumberParser` with the carriers you actually receive.
- **Carrier handling (planned):** only two carriers are used in practice. Narrow detection to their number
  formats so both scanned and typed numbers get the right carrier (manual entry currently ends up "Unknown"),
  and let the user pick or correct the carrier manually on the confirm card / manual-entry dialog.
- UI strings are inline English. Move them to `strings.xml` if a translation (e.g. German) is wanted.
