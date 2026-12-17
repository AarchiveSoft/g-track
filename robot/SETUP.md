# A3 robot: setup on VFS-01

The robot enters incoming Galaxus orders in A3. It runs on **VFS-01** as the Windows user
**`gtrack.a3`**. That user signs in automatically on the console when the server starts and stays
signed in. G-Track on VRD-01 gives the robot one order at a time. Afterwards G-Track checks the order in
the A3 database and emails the result to `ordp_notify_email` (Reto). How it works is described at the
top of `GTrackA3Robot.ps1` and `desktop/gtrack/a3entry.py`.

Already done (17.12.2026):
- AD user `gtrack.a3` (folder Ittigen, password never expires);
- member of `Res_lib_a3 lesen`, so it can start A3;
- temporarily in *Remote Desktop Users* on VFS-01;
- A3 starts for it without a separate login.

The setup has three parts:
- **A.** A first test you watch, without G-Track.
- **B.** Connecting it to G-Track.
- **C.** Making it permanent.

Do them in this order. Delete every test order in A3 afterwards (reference `999000001`).

---

## A. First test you watch (without G-Track)

**A1. Copy the files to VFS-01** (as your admin user):

1. Create the folder `C:\G-Track-Robot` on VFS-01.
2. Copy these files into it:
   - `GTrackA3Robot.ps1`
   - `test\test-job.json`
3. Allow only admins and the robot to use the folder. In PowerShell as admin:
   ```powershell
   icacls C:\G-Track-Robot /inheritance:r /grant:r "Administrators:(OI)(CI)F" "SYSTEM:(OI)(CI)F" "GRAPHICART\gtrack.a3:(OI)(CI)RX"
   ```

**A2. Watch it type without saving:**

1. In mRemoteNG, connect to VFS-01 as `gtrack.a3`. Keep the window large and in front.
2. Open PowerShell and run:
   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -File C:\G-Track-Robot\GTrackA3Robot.ps1 -JobFile C:\G-Track-Robot\test-job.json -NoSave
   ```
3. **Hands off the mouse and keyboard.** The robot:
   - starts A3 with the Galaxus address;
   - waits for the address window;
   - presses F6 and fills in the header (date, DPD, postage 0, reference `999000001`, `a`, internal note);
   - enters two positions: K6389 × 1 and K4132 × 2.

   With `-NoSave` it doesn't press Ctrl+S or Ctrl+W, and A3 stays open.
4. Look at the order in A3. Is everything in the right field? Then close it **without saving**.
5. Send me the log: `C:\Users\gtrack.a3\AppData\Local\G-Track-Robot\robot.log`. Each line shows which key went to which window.

If something went into the wrong field, don't continue. Send me the log and a screenshot, and I'll adjust the keystrokes.

**A3. The same with saving:**

1. Run the same command **without** `-NoSave`. This time the robot saves the order, closes it with Ctrl+W (so it isn't locked for Reto), and closes A3.
2. Tell me when it's done. I'll check the order in the database and tell you its number.
3. Then delete the order in A3.

> Per Alex's notes, A3 gives an order its number as soon as F6 is pressed. If a test was cancelled, look for an empty order in status *e* saved by `gtrack.a3` and delete it too.

---

## B. Connecting it to G-Track

**B1. Install G-Track 1.3.0 on VRD-01**, the same way as before:

1. Build the installer on your PC:
   ```powershell
   & "C:\Users\Hafner\Desktop\Aaron_C\Files_Software\G-Track\desktop\installer\build_installer.cmd"
   ```
2. Run `desktop\installer_output\G-Track-Desktop_Setup_v1.3.0.exe` on VRD-01.

**B2. Switch on the A3 entry.** On VRD-01:

1. Stop G-Track.
2. Open `C:\ProgramData\G-Track\config.json` in Notepad as admin and set:
   ```json
   "a3_entry_enabled": true,
   "ordp_notify_email": "r.lang@graphicart.ch",
   ```
   Leave everything else as it is. The settings for the Galaxus address (`a3_entry_address_id` 26864 = customer 35902), shipping (DPD) and internal note already have the right values.
3. Start G-Track again. It now creates the robot's secret, **`a3_robot_token`**, in config.json.

**B3. Give the robot the token.** On VFS-01, in `C:\G-Track-Robot`:

1. Create `robot.json`, using `robot.example.json` as the template:
   ```json
   {
     "server": "http://vrd-01.graphicart.ch:8765",
     "token": "<a3_robot_token from VRD-01>",
     "a3Exe": "D:\\a3\\lib\\a3.exe"
   }
   ```
2. Check that VFS-01 can reach G-Track:
   ```powershell
   Test-NetConnection vrd-01.graphicart.ch -Port 8765
   ```
   It should say `TcpTestSucceeded : True`.

**B4. Test the whole flow:**

1. On VRD-01, copy `test\GORDP_611005_999000001.xml` into `C:\ProgramData\G-Track\galaxus\inbox\`. In "local" mode G-Track reads Galaxus orders from there.
2. Within about 5 minutes, G-Track picks it up and confirms it (locally only), and the order waits for the robot.
3. On VFS-01, as `gtrack.a3` in mRemoteNG, run:
   ```powershell
   powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -File C:\G-Track-Robot\GTrackA3Robot.ps1 -Once
   ```
4. The robot fetches the order, types it, saves it and reports back. G-Track checks it.
5. **Reto gets an email** "Galaxus-Bestellung 999000001 → A3-Auftrag …", with prices, the original file attached, and a test reference.
6. Afterwards delete the test order in A3, and tell Reto it was a test.

---

## C. Making it permanent

**C1. Start the robot when `gtrack.a3` signs in.** On VFS-01, in PowerShell as admin:

```powershell
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -ExecutionPolicy Bypass -STA -WindowStyle Hidden -File C:\G-Track-Robot\GTrackA3Robot.ps1'
$trigger = New-ScheduledTaskTrigger -AtLogOn -User 'GRAPHICART\gtrack.a3'
$principal = New-ScheduledTaskPrincipal -UserId 'GRAPHICART\gtrack.a3' -LogonType Interactive
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit 0 -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew -AllowStartIfOnBatteries
Register-ScheduledTask -TaskName 'G-Track A3-Roboter' -Action $action -Trigger $trigger -Principal $principal -Settings $settings
```

- `ExecutionTimeLimit 0`: Windows would otherwise end the task after 3 days.
- `RestartCount`: if the robot crashes, Windows starts it again after a minute.

**C2. Automatic sign-in.**

1. Download **Autologon** from Microsoft Sysinternals: `https://learn.microsoft.com/sysinternals/downloads/autologon`. It's a small program from Microsoft, and the download is your decision.
2. On VFS-01, run `Autologon64.exe` as admin and enter:
   - Username `gtrack.a3`
   - Domain `GRAPHICART`
   - the password
3. Click **Enable**. Autologon stores the password encrypted, not as readable text in the registry.

**C3. Remove the robot's remote access.** From now on the robot works only on the console.

1. Sign out of every `gtrack.a3` mRemoteNG session: Start → user → *Sign out*.
2. On VFS-01: *Computer Management* → *Remote Desktop Users* → remove `gtrack.a3`.

> **Important:** never connect via RDP as `gtrack.a3` again. Windows would move the robot's console session into your RDP window, and when you disconnect, the session is locked and the robot stops. To check on the robot, use your admin user and the log:
> ```powershell
> Get-Content C:\Users\gtrack.a3\AppData\Local\G-Track-Robot\robot.log -Tail 30
> ```

**C4. Restart VFS-01 once**, outside office hours. After the restart:

1. `query session` shows `gtrack.a3` on `console` as *Active*.
2. The robot log shows `Robot 1.0 started` and no "G-Track not reachable" lines.
3. In the G-Track window on VRD-01, no "A3-Roboter meldet sich nicht" message appears.

---

## Everyday use and troubleshooting

- **Reto gets one email per order:**
  - "→ A3-Auftrag …" means entered and checked.
  - "bitte prüfen" means entered but different; the differences are listed.
  - "bitte in A3 erfassen" means the robot couldn't do it. The attached CSV goes onto Reto's "Webshop - A3" shortcut.
- **If the robot is off,** e.g. VFS-01 restarting or the user signed out, waiting orders go to Reto as "bitte in A3 erfassen" after 20 minutes. They are never typed later, so nothing gets entered twice.
- **To switch it off:** set `"a3_entry_enabled": false` on VRD-01 and restart G-Track. Orders then come by email as before.
- **To restart the robot** without signing in as it:
  ```powershell
  Start-ScheduledTask -TaskName 'G-Track A3-Roboter'
  ```
  (as admin on VFS-01).
- **If the password of `gtrack.a3` changes,** run Autologon again with the new password.
