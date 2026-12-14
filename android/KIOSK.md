# Kiosk phones (logistics Bern / Zürich)

G-Track can lock a phone to itself: it is the only app and the home screen, it comes back after a
reboot, there is no lock screen, and the screen stays on while charging (including the wireless
stand). Staff can't leave it; an admin can, with a PIN. This needs G-Track to be the phone's
**device owner**, which can only be set on a freshly set-up phone. The code is in
`app/src/main/java/com/softwaare/trackingnumber/kiosk/`.

## Before you start

- **The APK:** `app/build/outputs/apk/debug/app-debug.apk` (from `./gradlew assembleDebug`).
- **adb:** `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe` and a USB cable.
- **Signing key:** the APK is signed with the debug key of the PC that built it,
  `%USERPROFILE%\.android\debug.keystore`. **Back this file up.** A device-owner app can't be
  uninstalled, so an update signed with another key can't be installed, and the only way out is a
  factory reset. Build every future version on this PC, or with this key.

**adb in short:** the Android tool for a phone connected by USB. `adb devices` lists connected phones
("unauthorized" = confirm the prompt on the phone), `adb install file.apk` installs an app,
`adb shell …` runs a command on the phone. Every command below starts with the full path to adb.

## Setting up a phone (about 20 minutes)

1. **First start:** connect to Wi-Fi. **Skip every account** (Google, Motorola) and **don't set a screen
   lock** (no PIN, pattern or fingerprint). If an account gets added anyway, reset the phone and
   start again: step 3 fails with any account on the phone.
2. **USB debugging:** Settings → About phone → tap *Build number* 7 times. Then Settings → System →
   Developer options → *USB debugging* on. Connect the phone to the PC and allow the PC on the phone.
3. **Install G-Track and make it device owner** (PowerShell, in the folder with the APK):

   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install app-debug.apk
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" shell dpm set-device-owner com.softwaare.trackingnumber/.kiosk.KioskAdminReceiver
   ```

   The second line must answer `Success: Device owner set to package …`.
4. **TeamViewer Host, without a Google account:** TeamViewer's site only links QuickSupport, but
   Host is on the same server: `https://dl.teamviewer.com/mobile/TeamViewerHost.apk` (~68 MB).
   Download it on the PC and install it like G-Track:

   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" install TeamViewerHost.apk
   ```

   Open it on the phone and assign it to the company TeamViewer account (unattended access).

   **Screen-recording prompt:** Android asks "Aufnehmen oder Streamen mit der Host App starten?" at every
   connection, which makes unattended access impossible. This pre-approves it for TeamViewer Host
   (undo: `... PROJECT_MEDIA default`):

   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" shell appops set com.teamviewer.host.market PROJECT_MEDIA allow
   ```

   **Install only Host**, not QuickSupport as well: two TeamViewer apps get in each other's way.

   **Sessions dropping right after connecting:** Host drops every session until its own screen has
   been opened once since the phone started (a TeamViewer quirk, not caused by kiosk mode). In
   kiosk mode G-Track handles this: after every restart it opens Host for about 3 seconds and
   comes back by itself. Outside kiosk mode, open Host once by hand after a restart. After a
   TeamViewer update, restart the phone so the same happens again.

   Phone 1 (Zürich) also has Host exempted from battery saving. It's not known to be needed, but
   harmless:

   ```powershell
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" shell dumpsys deviceidle whitelist +com.teamviewer.host.market
   & "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe" shell cmd appops set com.teamviewer.host.market RUN_ANY_IN_BACKGROUND allow
   ```

   **Control (not just viewing) doesn't work yet on the Motorola edge 50 neo.** You see the screen
   and can transfer files, but clicks from the PC are ignored. On Motorola, input goes through
   Motorola's built-in enterprise service, and it rejects TeamViewer (phone log:
   `RemoteEnterpriseSdk: Error checking package name` / `EnterpriseEventInjectionManager: No
   certificate match`). It's the same with QuickSupport, and the licence (Corporate) isn't the
   cause. Probably Motorola expects the device-management app to approve TeamViewer first (Samsung
   works like that with Knox). TeamViewer support is looking into it: ticket #55385491 (December 2026).

   **Test a remote session now**, while the phone is still unlocked.
5. **Pair G-Track:** open G-Track. In G-Track Desktop's window, choose the *location* (Bern or
   Zürich) and scan its QR code, so scans are credited to the location rather than a person. Under
   Settings, set the device name (for example "Logistik Bern"), then *Verbindung testen*.
6. **Switch kiosk mode on:** the red bar at the top says *Kiosk-Handy – PIN einrichten*. Tap
   *Einrichten* → *PIN festlegen und Kiosk-Modus einschalten*. Use 4–8 digits and **put the PIN in the
   password manager**: without it, only a factory reset unlocks the phone.
7. **Check:**
   - Home and Recents do nothing; Back only goes back to the scan tab.
   - Restart the phone (hold power): it comes back straight into G-Track, with no lock screen.
   - On the stand the screen stays on.
   - **A TeamViewer session works while it's locked**, also right after a restart: you see
     G-Track's screen. (G-Track allows TeamViewer's apps next to itself in kiosk mode.)

## Maintenance (on site or through TeamViewer)

- **Unlock:** Settings tab → tap the version line at the bottom 7 times → PIN. After 5 wrong PINs
  it waits a minute, and longer after each further wrong PIN.
- The phone is now a normal phone with a red *Wartung – Kiosk-Modus ist aus* bar in G-Track. The
  Settings tab has *Kiosk-Modus einschalten*, *PIN ändern* and *Android-Einstellungen öffnen*.
- **Lock again:** *Kiosk-Modus einschalten* in the red bar or in Settings. Don't hand it back with
  the red bar showing.

## Updating G-Track

- **Through TeamViewer:** copy the new APK to the phone (file transfer, into *Download*). Unlock with
  the PIN, open *Files* → the APK → install (allow *Files* to install apps the first time), open
  G-Track, then *Kiosk-Modus einschalten*.
- **With the phone at hand:** `adb install -r app-debug.apk` (needs USB debugging, which stays on).

Pairing, the PIN and kiosk mode survive updates. Every new version needs a higher `versionCode`
in `app/build.gradle.kts` and the same signing key (see above).

## Retiring a phone

Unlock, then Settings → *Wieder normales Handy* → *Entfernen*. G-Track can then be uninstalled. A
factory reset does the same.
