# Next Android update (collected)

The Bern phone is on site since 16.12.2026, so APK updates are bundled. Install via a Bern PC
(USB + adb, see KIOSK.md) or when someone is there.

## To fix
- **Saving takes longer than the phone waits.** Assign / undo / Galaxus parcel give up after 5 s
  (`TrackingApp.kt`: readTimeout 5 s, callTimeout 10 s) and show "Server nicht verfügbar", although
  the server wrote the number. A cold order needs 2–5 s on the server (read ~2 s, write, mail check
  ~1 s). Fix: a separate client with ~20 s for writes; loading lists and the connection test stay
  short. Retrying is safe meanwhile: the server answers "already" (seen 16.12. with order 252563).
  Server side already shortened (16.12.): the mail and Galaxus checks reuse the order just read
  instead of two more queries (~1.3–1.8 s less), so it happens less often.
- **Wi-Fi password Android can't use.** Under 8 or over 63 characters, or non-ASCII (umlauts, €, §,
  typographic quotes), makes `addNetwork` fail and the dialog only says "Keine Verbindung". Check it
  before connecting and say what's wrong.

## Already done on the phones (no APK needed)
- Zürich: connected to FB220 (FRITZ!Box main Wi-Fi = office network); "GraphicArt" (FRITZ!Box guest
  access, isolated from the servers) is no longer saved.
