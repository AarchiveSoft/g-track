# Kiosk phones (logistics Bern / Zürich)

G-Track can lock a phone to itself: it is the only app and the home screen, it comes back after a
reboot, and there is no lock screen: the screen turns off after 30 minutes, and the power button
goes straight back to G-Track. Staff can't leave it; an admin can, with a PIN. This needs G-Track to be the phone's
**device owner**, which can only be set on a freshly set-up phone. The code is in
`app/src/main/java/com/softwaare/trackingnumber/kiosk/`.

## Before you start

- **The APK:** the signed release, `app/release/app-release.apk` (Android Studio → *Build →
  Generate Signed App Bundle or APK → APK*, key `00_Resources\Keys\g-track`, alias `g-track`, build
  type *release*). The same file as on the downloads page.
- **Never the debug APK** (`app-debug.apk`): it's signed with another key, so the release can't be
  installed over it later. A device-owner app can't be uninstalled either, so the only way out is a
  factory reset (that happened to both phones in December 2026). Check an APK with:

  ```powershell
  cd "C:\Users\Hafner\Desktop\Aaron_C\Files_Software\G-Track\android\app\release"
  & "$env:USERPROFILE\.jdks\jbr-21.0.11\bin\java.exe" -Xmx64m -jar "$env:LOCALAPPDATA\Android\Sdk\build-tools\34.0.0\lib\apksigner.jar" verify --print-certs app-release.apk
  ```

  It must show `O=GraphicArt AG`, not `CN=Android Debug`.
- **adb:** `%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe` and a USB cable.

**adb in short:** the Android tool for a phone connected by USB. `adb devices` lists connected phones
("unauthorized" = confirm the prompt on the phone), `adb install file.apk` installs an app,
`adb shell …` runs a command on the phone. In every new PowerShell window, first store adb's path
in a variable; the commands below use it (error "ungültiges Objekt" after `&` = the variable is
missing):

```powershell
$adb = "$env:LOCALAPPDATA\Android\Sdk\platform-tools\adb.exe"
& $adb devices
```

## Setting up a phone (about 20 minutes)

1. **First start:** connect to Wi-Fi. **Skip every account** (Google, Motorola) and **don't set a screen
   lock** (no PIN, pattern or fingerprint). **Untick all "recommended apps"** Motorola offers. If an
   account gets added anyway, reset the phone and start again: step 3 fails with any account on the
   phone.
2. **USB debugging:** Settings → About phone → tap *Build number* 7 times. Then Settings → System →
   Developer options → *USB debugging* on. Connect the phone to the PC and allow the PC on the phone.
3. **Install G-Track and make it device owner** (PowerShell, in the folder with the APK):

   ```powershell
   & $adb install app-release.apk
   & $adb shell dpm set-device-owner com.softwaare.trackingnumber/.kiosk.KioskAdminReceiver
   ```

   The second line must answer `Success: Device owner set to package …`.
4. **TeamViewer Host, without a Google account:** TeamViewer's site only links QuickSupport, but
   Host is on the same server: `https://dl.teamviewer.com/mobile/TeamViewerHost.apk` (~68 MB).
   Download it on the PC and install it like G-Track:

   ```powershell
   & $adb install TeamViewerHost.apk
   ```

   Open it on the phone and assign it to the company TeamViewer account (unattended access). After a
   factory reset the phone has a new TeamViewer ID: delete its old entry from the device list first.

   **Screen-recording prompt:** Android asks "Aufnehmen oder Streamen mit der Host App starten?" at every
   connection, which makes unattended access impossible. This pre-approves it for TeamViewer Host
   (undo: `... PROJECT_MEDIA default`):

   ```powershell
   & $adb shell appops set com.teamviewer.host.market PROJECT_MEDIA allow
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
   & $adb shell dumpsys deviceidle whitelist +com.teamviewer.host.market
   & $adb shell cmd appops set com.teamviewer.host.market RUN_ANY_IN_BACKGROUND allow
   ```

   **Control (not just viewing) doesn't work yet on the Motorola edge 50 neo.** You see the screen
   and can transfer files, but clicks from the PC are ignored. On Motorola, input goes through
   Motorola's built-in enterprise service, and it rejects TeamViewer (phone log:
   `RemoteEnterpriseSdk: Error checking package name` / `EnterpriseEventInjectionManager: No
   certificate match`). It's the same with QuickSupport, and the licence (Corporate) isn't the
   cause. Probably Motorola expects the device-management app to approve TeamViewer first (Samsung
   works like that with Knox). TeamViewer support is looking into it: ticket #55385491 (December 2026).

   **Test a remote session now**, while the phone is still unlocked.
5. **Remove the bloatware** (all reversible). Motorola preinstalls TikTok, Temu, games and app
   pushers that install more later. In kiosk mode nobody can open them, but they run in the
   background, notify and update themselves. `pm uninstall --user 0` removes an app for the phone's
   user (preinstalled ones are only hidden); undo with
   `& $adb shell cmd package install-existing <package>`, or a factory reset brings all back.

   Apps installed during setup (`-3` = not part of the system): remove all except G-Track and
   TeamViewer. Look at the list first:

   ```powershell
   & $adb shell pm list packages -3
   (& $adb shell pm list packages -3) -replace '^package:', '' | Where-Object { $_ -notmatch '^(com\.softwaare\.trackingnumber|com\.teamviewer\.)' } | ForEach-Object { $_; & $adb shell pm uninstall --user 0 $_ }
   ```

   Preinstalled extras (checked on the Motorola edge 50 neo; `Failure` = not on this phone, harmless):

   ```powershell
   $remove = @(
     'com.dti.motorola', 'com.aura.oobe.motorola', 'com.motorola.paks', 'com.motorola.paks.notification', 'com.motorola.appforecast', 'com.motorola.brapps',
     'com.facebook.appmanager', 'com.facebook.system', 'com.facebook.services', 'com.amazon.appmanager',
     'com.motorola.gamemode', 'com.motorola.livewallpaper3', 'com.motorola.timeweatherwidget', 'com.motorola.android.fmradio', 'com.motorola.audiorecorder', 'com.motorola.screenshoteditor',
     'com.motorola.mobiledesktop', 'com.motorola.mobiledesktop.core', 'com.motorola.motcameradesktop',
     'com.motorola.help', 'com.motorola.help.extlog', 'com.motorola.genie', 'com.motorola.motocare', 'com.motorola.demo', 'com.motorola.bug2go'
   )
   $remove | ForEach-Object { "$_ : " + (& $adb shell pm uninstall --user 0 $_) }
   ```

   What they are: app pushers (Digital Turbine `dti`, Aura, Moto paks/app forecast/Brazil bundle),
   Facebook and Amazon installer stubs, game mode, live wallpaper, weather widget, FM radio, voice
   recorder, screenshot editor, "Ready For" desktop mode, help/feedback/demo apps. **Keep everything
   else**, in particular `com.motorola.enterprise.*` (TeamViewer needs it), system updates
   (`ccc.ota`, `fota`), `sarcontrol`, `thermalservice`, `setup`, `launcher3` and anything with
   `overlay` or `systemui`.
6. **Pair G-Track:** open G-Track. In G-Track Desktop's window, choose the *location* (Bern or
   Zürich) and scan its QR code, so scans are credited to the location rather than a person. Under
   Settings, set the device name ("Gemeinsames Gerät Standort Bern" / "… Zürich"), then *Verbindung
   testen*. In G-Track Desktop → *Benutzer verwalten* → *Gemeinsame Geräte (Standorte)*, set Galaxus
   to *immer* for the location.
7. **Switch kiosk mode on:** the red bar at the top says *Kiosk-Handy – PIN einrichten*. Tap
   *Einrichten* → *PIN festlegen und Kiosk-Modus einschalten*. Use 4–8 digits and **put the PIN in the
   password manager**: without it, only a factory reset unlocks the phone.
   **Charging protection:** before locking (or later in maintenance), switch on Motorola's
   *Einstellungen → Akku → Ladeschutz* (may be called *Akkuzustand* / *Charging protection*), the
   permanent variant, not "adaptive". The phone then stops at 80 % on the stand instead of sitting at
   100 %, which keeps it cooler and the battery healthy. An app can't control charging itself.
   **Wi-Fi at the location:** G-Track has its own Wi-Fi setup (Settings → *WLAN* → *WLAN wählen*;
   without Wi-Fi a red *Kein WLAN* bar with *Einrichten* appears). It works while locked, without the
   PIN, so staff can join their network themselves (normal password Wi-Fi; not company Wi-Fi with a
   personal login). For this, G-Track switches location on and grants itself the location permission:
   Android only shows network names to such apps. The location's network must reach the server:
   check by opening the server's address in a browser on a PC there.
8. **Check:**
   - Settings → version at the bottom shows the release (e.g. 1.2.0).
   - Galaxus parcel: *Lieferscheine scannen* reads a delivery note.
   - Home and Recents do nothing; Back only goes back to the scan tab.
   - Restart the phone (hold power): it comes back straight into G-Track, with no lock screen.
   - The screen turns off after 30 minutes; the power button brings back G-Track without a lock
     screen. After 2 minutes without a scan the camera pauses (*Kamera pausiert – tippen zum
     Scannen*); this keeps the phone from getting hot on the stand.
   - Charging protection is on: on the stand the battery stays at about 80 %.
   - Volume keys do nothing; the scan sound plays at full notification volume (set when locking,
     also out of silent mode). In maintenance the volume can be changed again.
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
- **With the phone at hand:** `& $adb install -r app-release.apk` (`-r` = replace the installed
  version; needs USB debugging, which stays on).

Pairing, the PIN and kiosk mode survive updates. Every new version needs a higher `versionCode`
in `app/build.gradle.kts` and the same signing key (`00_Resources\Keys\g-track`, see above).

## Retiring a phone

Unlock, then Settings → *Wieder normales Handy* → *Entfernen*. G-Track can then be uninstalled. A
factory reset does the same: unlock, *Android-Einstellungen öffnen* → System → Optionen zum
Zurücksetzen → Alle Daten löschen.
