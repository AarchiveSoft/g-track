# G-Track

Scan a parcel label with the phone, tap the order, and the tracking number lands in the order in the ERP
(SQL Anywhere 16).

```
 Phone (android/)                    Server (desktop/)                 ERP database
 ┌───────────────────────┐  Wi-Fi   ┌──────────────────────────┐ ODBC ┌──────────────────────────┐
 │ scan label             │ ───────► │ G-Track Desktop (tray)   │ ───► │ do_stamm                 │
 │ pick order, Zuordnen   │  HTTP +  │ order list, assign/undo, │      │  .o3_versand_tracking_nr │
 │ History: undo, later   │  token   │ watchdog, pairing page   │      └──────────────────────────┘
 └───────────────────────┘          └──────────────────────────┘
```

| Folder | What | Open with |
|---|---|---|
| [`android/`](android/README.md) | G-Track app (Kotlin, Jetpack Compose) | Android Studio: *File › Open › android* |
| [`desktop/`](desktop/README.md) | G-Track Desktop: server, pairing page, ERP access (Python, PyQt6) | PyCharm: *Open › desktop* |

The two parts talk over a small HTTP API; it's documented in [`desktop/README.md`](desktop/README.md) under
"Protocol". Changes to the API go into one commit for both sides.

## Getting started on a new machine

```bash
git clone <repository URL> G-Track
```

**App:** open `android/` in Android Studio, which creates `local.properties` (SDK path) itself. The Gradle JDK
should be 17–21 (*Settings › Build Tools › Gradle › Gradle JDK*).

**Desktop:** the virtual environment isn't in git; create it once:

```bash
cd desktop
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
```

## Never commit

- **The app's signing keystore** (`*.jks`) and its passwords. Without it no update can be installed over an
  existing app, so keep it in a password manager plus a backup, not here.
- **`config.json`** of G-Track Desktop (DB login, tokens). It lives in `%LOCALAPPDATA%\G-Track\`.
- **Real customer data** in tests: use made-up names.

## History

This repository was assembled on 2026-10-30 from two separate ones with `git subtree`, so the full history
of both parts is kept (`git log -- android/`, `git log -- desktop/`).
