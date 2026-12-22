# G-Track Desktop

Server side of G-Track. A PyQt6 tray app that runs **once, centrally**, on an always-on machine. The
G-Track Android app talks to it over the company Wi-Fi:

1. **Scan.** The phone scans a parcel label.
2. **Pick.** The phone gets the user's recent orders from this app (`GET /orders`), and the user picks one.
3. **Write.** This app writes the tracking number into the order in the database (`POST /assign`), or
   removes it again (`POST /unassign`).

DB credentials and the ODBC driver live only on this machine. The phones only hold a token.

Received scans are also still logged to `TrackingNumbers.csv` (optionally copied to the clipboard), as in the
first version.

## Modes

| `db_connection` | `db_dry_run` | Behaviour |
|---|---|---|
| empty | any | **Demo orders.** Six made-up orders in memory, for trying the app without database access |
| set | `true` (default) | **Test mode.** Real orders are read, but writes are only logged (see below) |
| set | `false` | **Live.** The number is written to `do_stamm.o3_versand_tracking_nr` |

The current mode is shown in the window header.

In test mode every assignment logs what would happen, to the console and to `gtrack.log`:

```
DRY RUN (assign 1Z999AA10123456784, by max.muster) - nothing written:
  UPDATE do_stamm SET o3_versand_tracking_nr = ? WHERE o1_ordernummer = ? AND COALESCE(o3_versand_tracking_nr, '') = ?
  params: ['JJD000390000000001, 1Z999AA10123456784', '240502', 'JJD000390000000001']
  cell: 'JJD000390000000001' -> 'JJD000390000000001, 1Z999AA10123456784'
```

To watch it live, start from a console (`python gtrack_desktop.py`), not with `pythonw` or the `.exe`.

## How a write is guarded

Each write is checked in five ways:
- **Fixed statements:** only the fixed, parameterized statements in `gtrack/database.py` are run. Input is never pasted into SQL.
- **Valid input:** order numbers and tracking numbers must match strict patterns; anything else gets a 400.
- **Right customer:** the phone also sends the order's `addressId`. If it doesn't match the order, nothing is written.
- **No lost updates:** the UPDATE only applies if the cell still holds the value read just before. Exactly one row
  must change; otherwise it's rolled back and the phone gets *"zwischenzeitlich geändert"*.
- **No truncation:** the column width is read from `SYS.SYSTABCOL`. If the numbers wouldn't fit, the answer is
  *"Feld voll"* instead of a cut-off value.

Two more behaviours make repeats and undo safe:
- **Repeats are harmless:** a number that is already in the cell gives `"already"` and nothing is written,
  e.g. when the phone retries after a lost answer.
- **Undo:** `/unassign` removes exactly that number and leaves the others.

## Configuration

`config.json` is created on first start. The installed version keeps it in `%ProgramData%\G-Track\` (only SYSTEM and
administrators can read it, because it holds the database login); a source run uses `%LOCALAPPDATA%\G-Track\`.
The log `gtrack.log` and, by default, `TrackingNumbers.csv` are in the same folder. **Konfigurationsordner** in the window's settings opens that folder. Fields not set in the window:

```json
{
  "db_connection": "DSN=a3;UID=...;PWD=...",
  "db_dry_run": true,
  "server_name": "gtrack.firma.local",
  "order_lookback_days": 7,
  "tracking_max_length": 0,
  "web_page": true,
  "users": {
    "joerg.beispiel": { "name": "Jörg" },
    "f.mueller":         { "name": "Franzi" }
  },
  "locations": {
    "1": { "name": "Bern" },
    "2": { "name": "Zürich" }
  },
  "mail_enabled": false,
  "mail_test_mode": true,
  "mail_test_recipient": "a.hafner@graphicart.ch",
  "mail_from": "noreply@graphicart.ch",
  "mail_reply_to": "info@graphicart.ch",
  "mail_send_time": "18:00",
  "dpd_classic_service_codes": [],
  "smtp_server": "smtp-relay.gmail.com",
  "smtp_port": 587,
  "smtp_starttls": true,
  "smtp_local_hostname": "graphicart.ch"
}
```

- **Edit users in the window under *Benutzer verwalten …***, not in the file. The table holds every login from the
  database plus the configured ones. Per login you set three things:
  - *Anzeigen:* unticked logins such as `Frontdesk` aren't offered on the pairing page.
  - *Name:* empty means the automatic name.
  - *Standort:* the person's chip on the phone only offers this location. *alle* offers every location.

  These are stored as `"hidden": true`, `"name"` and `"location"` under `users`. Tokens are kept.
- **`users`** is otherwise only needed for exceptions. Names are derived automatically: `max.muster` becomes "Max",
  `f.mueller` becomes "F. Mueller", and `Frontdesk` stays "Frontdesk". Two people with the same first name get
  their last initial ("Lukas B."). Add an entry where that isn't right, for example umlauts (`joerg` → "Jörg").
  Logins come from the database (last 180 days) plus this list.
  - Each user's personal `token` is added automatically when their QR code is first shown.
  - Delete a user's `token` to lock out that phone; a new code is created on the next visit to the web page.
- **`tracking_max_length`** is the column width; `0` reads it from the database.
- **`server_name`** is the DNS name the phones use. When set, every pairing code contains it, no matter how the
  pairing page was opened (also via IP). Empty: see the next section.
- **`mail_…`, `smtp_…`, `dpd_classic_service_codes`:** customer emails, see the next section.
- Restart the app after editing the file (installed: open and close the window once, or restart the task).

## Customer emails with the tracking link

Off by default (`mail_enabled`). When on, the phone asks for an email with each assignment (`"notify"`), either
automatically or after a Yes/No question if *E-Mail manuell prüfen* is on in the app's settings.

- **When:** all emails of the day go out together at `mail_send_time` (18:00, after work). A number assigned
  after that goes out at that time the next day. Until then the email can be stopped in the app's *History*; an undo stops it too.
  All numbers of an order that are due together go into one email.
- **On the phone:** the order list already says per order whether an email is possible. The app only asks where it is,
  and warns before assigning when the customer has no email address.
- **Who:** the delivery address's email (`do_stamm.o3_lieferadresse_e_mail`), else the customer's
  (`adresse.a1_e_mail`). Fields with several addresses are split. Language from `adresse.a1_sprache`
  (`d`, `f`, `e`; German otherwise).
- **Which parcels:**
  - **Swiss Post:** always.
  - **DPD:** only **DPD Classic**, because DPD Comfort notifies the customer itself. The shipping method decides
    first (`o2_spedition` starting with `DPD CLASSIC` or `DPD COMFORT`). If it says neither (plain `DPD`, typos),
    the service code from the DPD label decides: it must be listed in `dpd_classic_service_codes`. That list is
    empty until a real Classic label has confirmed its code (Comfort labels show `328`).
  - **Other carriers:** none.
- **Never twice:** a number gets at most one email, also when assigned again. Sent numbers are remembered for
  60 days in `mail_queue.json` (next to `config.json`), which also keeps pending emails across restarts.
- **Look and texts:** the layout is `assets/Mailing/tracking_email.html` (Jinja2), with one box and button per
  parcel. The words in German, French and English are in `_TEXTS` in `gtrack/mail.py`. To check a change,
  run `.venv\Scripts\python assets\Mailing\render_preview.py` and open the `tracking_email_preview_*.html` files;
  they're rendered by the same code that sends. A plain-text version goes along for mail apps without HTML.
- **Test mode** (`mail_test_mode`, on by default): every email goes only to `mail_test_recipient` (several
  addresses in one text, separated by commas), marked `[TEST]`, with the real recipients in a box on top.
  Without a test recipient nothing is sent.
- **Copies for checking** (`mail_copy_to`, live mode only): these addresses get a separate copy of every customer
  email, marked `[KOPIE]`, with the real recipients on top. Customers never see it. Leave it blank to stop.
- **Sending:** SMTP with STARTTLS. `smtp_user`/`smtp_password` stay empty for a relay that accepts mail by the
  sender's IP address, like the Google Workspace SMTP relay. The server's **public** IP must be allowed there;
  each site has its own (find it with `Invoke-RestMethod https://api.ipify.org` on the server).
- The window and `gtrack.log` show the mode (`Tracking-Mails: aus / Testmodus / live`), every email sent, and
  emails that failed after 6 attempts (5 minutes apart).

## Personal phones and shared devices

There are two kinds of pairing code:

| Code | Orders on the phone | Written by (log) |
|---|---|---|
| **Personal** (`users`) | invoiced in the last `order_lookback_days`, last saved by that person | the login |
| **Location** (`locations`, = `art_proto.p2_lagerort`) | invoiced in the last `order_lookback_days`, with at least one item in that stock location. Mixed orders appear for both locations | "Gerät Zürich" |

A location code suits a shared company phone, or orders you saved for a colleague. Each order on the phone
lists its locations ("Bern", "Zürich", or both).

## Pairing phones: the internal web page

`http://<server>:<port>/` shows *"Wer nutzt das Handy?"*. Pick a person or a location to get the QR code to
scan in G-Track.

The host in the code is `server_name` if set. Otherwise it's the name the browser used: if the page was opened as
`gtrack.graphicart.ch`, the phones use that name too. Two exceptions fall back to the server's IP address, because
Android can't resolve them: `localhost`, and bare Windows computer names without a dot (`SERVER01`).

**Friendly address.** Give the server a DNS name. The simplest option is a new public A record such as
`gtrack.graphicart.ch` that points to the server's **internal** IP (e.g. `192.168.100.236`). Outside the company
the name leads nowhere, and inside it works on PCs and phones. Things to note:
- **Don't reuse `downloads.graphicart.ch`**; that name already belongs to a website.
- **Router DNS-rebinding protection:** some routers refuse public names that point to private IPs. Then add an
  exception in the router, or use an internal DNS entry instead.
- **Dropping `:8765` from the URL:** set `"port": 80`. Phones paired before then must scan their code again.
- **HTTPS-only domains:** if `graphicart.ch` sends HSTS with `includeSubDomains`, browsers force HTTPS and the
  page won't load over plain HTTP. In that case use a name outside that domain.

The page needs no login. **Only make it reachable inside the company network**, because whoever sees a
code can write tracking numbers. Set `"web_page": false` to turn it off.

The QR code in the app window is the **PC token**. It's not bound to a person, so for orders the phone has to
send `?user=`.

## Checking the SQL against the real database (read-only)

```bash
.venv\Scripts\python check_db.py "DSN=a3" max.muster
```

This prints the column width, users and recent orders, without writing anything. With an order number added
(`... max.muster 240512`) it also shows the dry-run statement for that order.

## Protocol

Every request except the web page needs the header `X-Auth-Token`.

| Request | Answer |
|---|---|
| `GET /ping` | `{"status":"ok","dryRun":true,"mail":{"enabled":bool,"testMode":bool},"user":"max.muster","userName":"Max"}` (`user` only with a personal token) |
| `POST /scan` with `scanId, trackingNumber, carrier, barcodeFormat, rawValue, scannedAt, device` | `{"status":"ok"}` or `"duplicate"`. Logs to CSV, unchanged from the first version |
| `GET /orders` (`?user=` with the PC token, optional `&q=` search, `&trackingNumber=&serviceCode=`) | `{"orders":[{"orderNumber","addressId","firstName","lastName","zip","invoiceDate","shipping","trackingNumbers":[...],"mail"?:{"possible","reason"}}],"mail":{...}}`, newest first. With emails on and a `trackingNumber`, each order says whether it would get an email (`reason` e.g. `no_email`); the addresses themselves stay on the server |
| `POST /assign` with `{"orderNumber","trackingNumber","addressId","notify"?,"serviceCode"?}` | `{"status":"ok"\|"already"\|"dry_run","trackingNumbers":[...],"dryRun":bool,"mail":{...}}` |
| `POST /unassign` (same body) | `{"status":"ok"\|"not_assigned"\|"dry_run", ...}`; stops a pending email |
| `POST /check` with `{"items":[{"orderNumber","trackingNumber"}]}` | `{"results":[{"orderNumber","trackingNumber","status":"present"\|"missing"\|"unknown","mail":{...}}]}` |
| `POST /mail/cancel` with `{"orderNumber","trackingNumber"}` | `{"status":"ok","mail":{...}}`; `409` if already sent |
| `GET /users` | `{"users":[{"login","name"}]}` for a selection list |
| wrong or missing token | `401` |
| invalid input | `400` with a `message` |
| order not found | `404` with a `message` (German, shown on the phone) |
| wrong customer, cell changed meanwhile, field full | `409` with a `message` |
| database unreachable, CSV locked | `503`, try again later |

`mail` per number: `{"status":"none"|"pending"|"sent"|"cancelled"|"skipped"|"failed","sendAt","sentAt","reason"}`
(times local, e.g. `2026-11-02T17:00:00`; `reason` for skipped ones: `no_email`, `dpd_comfort`, `dpd_not_classic`, …).

Pairing link: `gtrack://pair?v=1&host=…&port=…&token=…&name=<PC>[&user=<login>&userName=<name>]`

## Order query

```sql
SELECT ds.o1_ordernummer, ap.p1_adress_id, a.a1_vorname, a.a1_name, a.a1_plz,
       MAX(COALESCE(ap.p1_rechnungsdatum, ap.p1_lieferdatum, ap.p1_buchungsdatum)) AS belegdatum,
       ds.o2_spedition, ds.o3_versand_tracking_nr, ds.o1_user_name_last_update,
       LIST(DISTINCT ap.p2_lagerort), ds.o1_status
FROM do_stamm ds
JOIN art_proto ap ON ap.p1_ordernummer = ds.o1_ordernummer
JOIN adresse a    ON a.a1_adress_id    = ap.p1_adress_id
WHERE COALESCE(ap.p1_rechnungsdatum, ap.p1_lieferdatum, ap.p1_buchungsdatum) >= ?   -- today - lookback
  AND ds.o1_status IN ('l', 'f')            -- delivery note, invoice
  AND ds.o1_user_name_last_update = ?       -- or: order has an item in stock location ?
  AND (ds.o2_spedition LIKE 'Post%' OR ds.o2_spedition LIKE 'DPD%')
GROUP BY ...                                -- one row per order (art_proto has one row per item)
ORDER BY belegdatum DESC
```

**Which date:** the invoice date, else the delivery date, else the posting date. In the data (checked 2026-10-29),
`p1_rechnungsdatum` is also filled for **delivery notes** (status `l`, holding the delivery-note date), while
`p1_buchungsdatum` stays empty until an order is posted. A filter on the posting date alone would have dropped 13 of
the 14 delivery notes in one week. The phone shows whether an order is an invoice or a delivery note
(`documentType`).

All statements are in `gtrack/database.py`.

## Run, test, build

```bash
.venv\Scripts\pip install -r requirements.txt
```

```bash
.venv\Scripts\python gtrack_desktop.py
```

```bash
.venv\Scripts\python -m pytest tests
```

```bash
installer\build_installer.cmd
```

This builds `dist\GTrack\` with PyInstaller and then `installer_output\G-Track-Desktop_Setup_v<version>.exe` with
[Inno Setup 6](https://jrsoftware.org/isinfo.php). For a new version, raise it in `installer\GTrack.iss` and
`gtrack\__init__.py`. Installing an update over the old version keeps the config, users and tokens.

The `.exe` needs the **64-bit** SQL Anywhere 16 ODBC driver on the server, and a 64-bit **System** DSN (the
background task runs as SYSTEM and can't see user DSNs).

### Installed: running in the background

The installer registers the scheduled task **G-Track**. It runs `GTrack.exe --background` (no window, no tray) as
SYSTEM at boot, so the server works without anyone signed in, and again every 5 minutes, which restarts it should it
ever stop. A start while G-Track is already running exits at once. The installer also adds a firewall rule for
`GTrack.exe` (domain and private networks) and limits `%ProgramData%\G-Track` to SYSTEM and administrators.

**Opening the window** (Start menu, asks for admin rights) ends the background copy and takes over; **closing it**
hands back to the background. Only one copy can own the port and the files at a time. While the window is closed,
activity and watchdog warnings go to `gtrack.log`; the phones show watchdog warnings in *History* either way.
Pending watchdog re-checks are kept in memory, so they're lost when the window takes over or the server restarts.

**Checking a server without a phone:** `installer\check_server.ps1`, run on the server, goes through the order
list, assign, undo and email queue like the app does. It only runs with `db_dry_run` on and emails in test mode.

**Editing `config.json` by hand** on the server, the easy way: open the G-Track window (it takes over from the
background task), click **Konfigurationsordner**, edit `config.json` in an editor started as administrator, then click
**Neu starten**: G-Track reads the file again. Settings changed in the window meanwhile only update their own fields,
so the edit isn't overwritten. Without the window: the task starts G-Track every 5 minutes, which can happen between
stopping it and saving, and it would then run with the old file. So disable the task first (admin PowerShell):

```powershell
Disable-ScheduledTask G-Track | Out-Null; Stop-ScheduledTask G-Track
# edit C:\ProgramData\G-Track\config.json (UTF-8)
Enable-ScheduledTask G-Track | Out-Null; Start-ScheduledTask G-Track
Get-Content C:\ProgramData\G-Track\gtrack.log -Tail 1 -Encoding UTF8   # shows the database mode
```

From source, `--minimized` starts in the tray only, and `--background` runs like the task. Without the task (source
runs, other PCs) closing the window keeps the receiver running in the tray; quit via the tray menu.

## Project layout

| Path | Purpose |
|---|---|
| `gtrack_desktop.py` | Entry point: logging, single-instance lock, Qt app |
| `check_db.py` | Read-only check of the queries against the real database |
| `gtrack/app.py` | Controller for the window: wires services, window and tray together |
| `gtrack/services.py` | Builds config, orders, API, server and watchdog (shared by window and background) |
| `gtrack/background.py` | `--background` mode: no window, events go to the log |
| `installer/` | Inno Setup script, task registration (`register_task.ps1`), build script |
| `gtrack/api.py` | Endpoints, authentication, routing (no HTTP, no Qt, so it's easy to test) |
| `gtrack/server.py` | HTTP transport (stdlib, background threads) |
| `gtrack/orders.py` | Assign/undo logic, guards, dry run |
| `gtrack/database.py` | SQL Anywhere repository (pyodbc) and demo data |
| `gtrack/users.py` | Friendly names and personal tokens |
| `gtrack/web.py` | Internal pairing page |
| `gtrack/store.py` | Scan validation, CSV log, deduplication |
| `gtrack/receiver.py` | Hands events from server threads to the GUI thread |
| `gtrack/main_window.py`, `qr_widget.py`, `theme.py` | Window |
| `gtrack/pairing.py`, `autostart.py`, `config.py` | Helpers |
| `gtrack/ordp.py`, `delr.py`, `invo.py`, `edi.py`, `galaxus.py` | Galaxus EDI: orders in, confirmations, dispatch notices, invoices |
| `gtrack/canp.py` | Cancellation requests from Galaxus (CANP): alert by email (`cancel_notify_email`), answered per article on the `/storno` page (CANR) |
| `gtrack/a3entry.py` | Galaxus orders entered in A3 by the A3 robot, checked in the database, result by email |
| `../robot/` | The A3 robot (PowerShell, runs on VFS-01 as `gtrack.a3`) and its setup guide `SETUP.md` |

## Open points

- **Tracking links (groundwork for customer notifications):** `gtrack/carriers.py` detects the carrier from the
  number (Post: 18 digits starting with `99`; DPD: 14 digits) and builds the public tracking link. **Check both
  link templates once by hand** before anything goes out to customers.
- **Quick switch "my orders ↔ location" (built 2026-10-29: server and app logic; chips UI pending):** on a personal phone, switch to the
  location view without scanning another code, e.g. for an order saved for a colleague, then switch back.
  The plan:
  - **Server:** personal tokens may also ask for `GET /orders?location=<id>` (today only the PC token can choose).
    The log still shows the person, which is better than "Gerät Zürich".
  - **App:** two chips on the order screen, *"Meine Aufträge | Standort Zürich"*, so it takes one tap without
    opening Settings (decided). Plus a default location in Settings. On phones paired to a location the chips
    don't appear at all.
- **Narrow the list by carrier (idea, not a priority):** detect the carrier from the scanned number (Post numbers
  start with `9937`) and only show orders with a matching shipping method (`Post%` or `DPD%`). Show the full list
  when the carrier is unknown.
- **Shipping filter:** only `Post%` and `DPD%` are listed. A pickup typed in as "Post …" would still slip
  through; that's rare.

- **Delivery address versus customer address:** the list shows the customer (`art_proto.p1_adress_id`).
- **Android side:**
  - order list after the scan, with a confirm button;
  - undo from History;
  - an *"assign later"* queue when the server can't be reached;
  - reading `user`/`userName` from the pairing link.
