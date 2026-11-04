<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.svg">
  <img src="docs/assets/logo.svg" alt="G-Track" width="320">
</picture>

### Scan the parcel, tap the order, done.

Tracking numbers go from the parcel label straight into the ERP order: no typing, no copy and paste.

<p>
  <img alt="Android 8.0+" src="https://img.shields.io/badge/Android-8.0%2B-3DDC84?logo=android&logoColor=white">
  <img alt="Kotlin" src="https://img.shields.io/badge/Kotlin-2.0-7F52FF?logo=kotlin&logoColor=white">
  <img alt="Jetpack Compose" src="https://img.shields.io/badge/Jetpack%20Compose-Material%203-4285F4?logo=jetpackcompose&logoColor=white">
  <img alt="Python" src="https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white">
  <img alt="PyQt6" src="https://img.shields.io/badge/PyQt-6-41CD52?logo=qt&logoColor=white">
  <img alt="SQL Anywhere 16" src="https://img.shields.io/badge/SQL%20Anywhere-16-006B8D">
  <img alt="Status: pilot" src="https://img.shields.io/badge/status-pilot-F0B35E">
  <img alt="License: proprietary" src="https://img.shields.io/badge/license-proprietary-9A9A9C">
</p>

[Features](#features) ·
[How it works](#how-it-works) ·
[Getting started](#getting-started) ·
[Configuration](#configuration) ·
[Deployment](#deployment) ·
[Development](#development) ·
[Roadmap](#roadmap)

</div>

---

## Overview

G-Track has two parts:

- **The Android app.** The phone reads the barcode on a parcel label with the camera and shows the user's recent
  orders. One tap writes the tracking number into the chosen order.
- **G-Track Desktop.** A small server on an always-on machine. It is the only part that talks to the ERP database,
  so database credentials never leave the server. It also pairs phones and reports anything that goes wrong.

### The app

<table>
  <tr>
    <td width="25%" valign="top" align="center">
      <img src="docs/assets/screenshots/app-scan.jpg" alt="Scanner with aiming frame, torch and manual entry">
      <br><sub><b>1 · Scan</b><br>aim at the label barcode</sub>
    </td>
    <td width="25%" valign="top" align="center">
      <img src="docs/assets/screenshots/app-orders.png" alt="Order list after a scan, with filter chips and search">
      <br><sub><b>2 · Pick the order</b><br>own orders or the location's</sub>
    </td>
    <td width="25%" valign="top" align="center">
      <img src="docs/assets/screenshots/app-history.png" alt="History with scans waiting to be assigned">
      <br><sub><b>3 · History</b><br>assign later, undo</sub>
    </td>
    <td width="25%" valign="top" align="center">
      <img src="docs/assets/screenshots/app-settings.png" alt="Settings with the read-only connection card">
      <br><sub><b>Settings</b><br>paired once via QR code</sub>
    </td>
  </tr>
</table>

### G-Track Desktop

<table>
  <tr>
    <td width="62%" valign="top">
      <img src="docs/assets/screenshots/desktop-window.png" alt="G-Track Desktop: received numbers, assignments and a watchdog warning">
      <p align="center"><sub><b>Server window</b>: received numbers, assignments, a red watchdog warning</sub></p>
    </td>
    <td width="38%" valign="top">
      <img src="docs/assets/screenshots/pairing-code.png" alt="Personal pairing code on the internal web page">
      <p align="center"><sub><b>Pairing page</b>: one personal QR code per user</sub></p>
    </td>
  </tr>
</table>

<sub>Desktop screenshots use demo data; customer details in the app screenshots are redacted.</sub>

## Features

<table>
  <tr>
    <td width="50%" valign="top">

**📷 Scanning**
- Reads Code 128, Code 39, ITF, DataMatrix, PDF417, QR and Aztec codes (the 2D code on DPD labels)
- Recognises Swiss Post and DPD numbers (scanned or typed)
- Manual entry and torch for poorly printed labels
- Duplicate warning for numbers that were already scanned

**📦 Order assignment**
- The user's recent orders (invoices and delivery notes) for the last 7 days, newest first
- Filter chips: *My orders* or the user's stock location (Bern / Zürich)
- Search by name, order number or postcode

</td>
    <td width="50%" valign="top">

**🛡️ Safe writes**
- Existing ERP content is never rewritten; numbers are only appended
- Guarded `UPDATE`: changes nothing if the order changed in the meantime
- Test mode logs the exact statement instead of writing
- **Watchdog:** reports numbers the ERP overwrote when an order was saved while open

**🔁 Corrections and offline use**
- *Undo* removes exactly the assigned number from the order
- *Assign later* for scans taken while the server was unreachable
- Every scan is stored on the phone first, so nothing is lost

</td>
  </tr>
</table>

**👥 Pairing and users:** each person gets a personal QR code from the internal web page; shared devices get one
per stock location. Users, display names and home locations are managed in G-Track Desktop. Phones never see a
database password.

## How it works

```mermaid
flowchart LR
    App["📱 <b>G-Track app</b><br/>scan · pick order · history"]
    subgraph Server["🖥️ G-Track Desktop"]
        direction TB
        API["HTTP API<br/>token check"] --> Orders["Order service<br/>guarded writes"]
        Watchdog["Watchdog<br/>re-checks after writes"]
    end
    DB[("ERP database<br/>SQL Anywhere 16")]

    App -- "Wi-Fi · HTTP" --> API
    Orders -- ODBC --> DB
    Watchdog -. ODBC .-> DB
```

Phones are paired once by scanning a QR code from G-Track Desktop's internal web page.

<details>
<summary><b>What happens on one scan</b></summary>

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant App as G-Track app
    participant S as G-Track Desktop
    participant DB as ERP database

    U->>App: scan parcel label
    App->>S: GET /orders
    S->>DB: recent orders of this user
    S-->>App: order list
    U->>App: tap order, "Zuordnen"
    App->>S: POST /assign
    S->>DB: read cell, then guarded UPDATE (append number)
    S-->>App: ok
    Note over S,DB: Watchdog re-reads after 1, 5 and 15 minutes
```

</details>

## Repository layout

```text
G-Track/
├── android/              Android app (Kotlin, Jetpack Compose, CameraX, ML Kit, Room)
│   ├── app/src/main/     app code and resources (German and English)
│   ├── app/src/test/     unit tests (parser, pairing, JSON)
│   └── app/schemas/      Room database schemas, needed for migrations
├── desktop/              G-Track Desktop (Python, PyQt6, pyodbc)
│   ├── gtrack/           API, order service, watchdog, pairing page, UI
│   ├── tests/            pytest suite, runs against demo data
│   └── check_db.py       read-only check of the SQL against the real database
└── docs/assets/          logo and screenshots for this README
```

Each part has its own detailed README: **[android/README.md](android/README.md)** ·
**[desktop/README.md](desktop/README.md)** (including the full HTTP protocol).

## Getting started

### Prerequisites

| | App | Desktop |
|---|---|---|
| **Tooling** | Android Studio (Ladybug or newer), JDK 17–21 | **64-bit** Python 3.12+ (developed on 3.14); PyQt6 and the ODBC driver need 64-bit |
| **Runtime** | Android 8.0 (API 26) or newer, camera | Windows, 64-bit SQL Anywhere 16 ODBC driver |
| **Network** | Phone and server in the same network | port 8765 open in the firewall (configurable) |

### 1. Clone

```bash
git clone <repository URL> G-Track
```

### 2. G-Track Desktop

```bash
cd G-Track/desktop
py -3.14 -m venv .venv      # 64-bit Python; plain "python" may be another version
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python gtrack_desktop.py
```

Without a database configured, it starts in **demo mode** with made-up orders, so you can try the whole flow
straight away.

### 3. The app

Open `G-Track/android` in Android Studio and press **Run**. Then scan the QR code shown in G-Track Desktop (or a
personal one from `http://<server>:8765/`) in the app's *Scan* tab.

## Configuration

G-Track Desktop keeps its settings in `config.json`: `%ProgramData%\G-Track\` when installed,
`%LOCALAPPDATA%\G-Track\` when run from source. Most of them can be changed in its window (*Benutzer verwalten …*,
port, CSV file).

| Setting | Default | Purpose |
|---|---|---|
| `db_connection` | *(empty: demo mode)* | ODBC connection string, e.g. `DSN=…` |
| `db_dry_run` | `true` | `true`: read real orders, only log what would be written |
| `order_lookback_days` | `7` | how far back orders are offered on the phone |
| `users` | *(auto)* | display name, hidden flag and home location per DB login |
| `locations` | Bern, Zürich | stock locations (`art_proto.p2_lagerort`) for shared devices |
| `web_page` | `true` | internal pairing page at `http://<server>:<port>/` |
| `server_name` | *(empty)* | DNS name put into every pairing QR code, e.g. `gtrack.firma.local` |
| `mail_enabled` | `false` | customer emails with the tracking link (Post, DPD Classic) |
| `mail_test_mode` | `true` | send every email only to `mail_test_recipient` |

The full reference, including the SQL used, is in **[desktop/README.md](desktop/README.md)**.

## Deployment

- [ ] **Server:** build the installer (`desktop\installer\build_installer.cmd`) and run it on an always-on machine.
      It sets up the background task (runs at boot, also without anyone signed in) and the firewall rule.
      Then set up a 64-bit **System** DSN.
- [ ] **Address:** give the server a DNS name **before** pairing phones and enter it as `server_name`; changing it
      later means re-pairing.
- [ ] **Live mode:** set `db_dry_run` to `false`; turn off clipboard and scan notifications on the server.
- [ ] **Users:** in *Benutzer verwalten*, hide shared PC logins and set everyone's location.
- [ ] **App:** build a signed release APK (*Build › Generate Signed App Bundle / APK*) and test it once on a real
      device.
- [ ] **Team rule:** close the order in the ERP before scanning. If a warning still appears in *History*, close the
      order and tap *Erneut zuordnen*.

## Development

```bash
# Desktop: 74 tests, demo data only, no database needed
cd desktop && .venv\Scripts\python -m pytest
```

```bash
# App: 48 unit tests
cd android && gradlew testDebugUnitTest
```

**Conventions**

- **API changes** touch both parts: change app and server **in the same commit**.
- **Database changes** in the app need a new Room schema version; commit the generated file in `app/schemas/`.
- **Strings** shown in the app go into `strings.xml` in English **and** German (`values-de`).
- **No real data in tests:** use made-up customers and users (`max.muster`, *Muster & Co. AG*).
- **Checking SQL against the real database:** use `desktop/check_db.py`; it only reads.

## Security

- **Phones only hold a token.** The database login stays in the server's `config.json`, outside this repository.
- **Personal tokens can be revoked one by one** (delete the token in `config.json`); shared devices use per-location
  tokens.
- **The pairing page has no login.** Make it reachable **only inside the company network**.
- **The API uses plain HTTP inside the LAN.** HTTPS is on the roadmap in case it is ever needed beyond it.
- **Never commit** the app's signing keystore (`*.jks`), `config.json` or real customer data. `.gitignore` guards
  against the first two.

## Roadmap

- [x] Scan, pick order, write to ERP
- [x] Personal and shared-device pairing via QR code
- [x] Undo, assign later, watchdog for overwritten numbers
- [ ] Release build and central server rollout
- [ ] Narrow the order list by carrier (a Post scan only shows Post orders)
- [ ] Customer emails with tracking links (Post / DPD Classic): built, in test mode
- [ ] Find the server by name on the network (mDNS), optional HTTPS

## License

Internal project. All rights reserved. Not licensed for use, copying or distribution outside the company.
