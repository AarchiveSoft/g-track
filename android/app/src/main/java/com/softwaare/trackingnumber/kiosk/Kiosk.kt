package com.softwaare.trackingnumber.kiosk

import android.Manifest
import android.app.Activity
import android.app.ActivityManager
import android.app.admin.DeviceAdminReceiver
import android.app.admin.DevicePolicyManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.UserManager
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.provider.Settings
import android.util.Log

/**
 * Kiosk mode for the shared logistics phones: G-Track is the only app (lock task mode), it is the
 * home screen, starts after a reboot and the phone has no lock screen. Needs G-Track to be the
 * device owner, set once over USB on a freshly reset phone (see android/KIOSK.md):
 *
 *     adb shell dpm set-device-owner com.softwaare.trackingnumber/.kiosk.KioskAdminReceiver
 *
 * On every other phone none of this does anything.
 */
class KioskAdminReceiver : DeviceAdminReceiver()

class Kiosk(context: Context) {

    private val context = context.applicationContext
    private val dpm = context.getSystemService(DevicePolicyManager::class.java)
    private val admin = ComponentName(context, KioskAdminReceiver::class.java)
    private val home = ComponentName(context, "${context.packageName}.KioskHome")

    val isDeviceOwner: Boolean
        get() = dpm.isDeviceOwnerApp(context.packageName)

    /** Lock the phone to G-Track. Call from the resumed activity (startLockTask needs it). */
    fun enter(activity: Activity) {
        if (!isDeviceOwner) return
        runCatching {
            dpm.setLockTaskPackages(admin, allowedPackages())
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                // Power menu (to restart) and clock/battery in the status bar; no notifications,
                // no home or recents.
                dpm.setLockTaskFeatures(
                    admin,
                    DevicePolicyManager.LOCK_TASK_FEATURE_GLOBAL_ACTIONS or
                        DevicePolicyManager.LOCK_TASK_FEATURE_SYSTEM_INFO,
                )
            }
            dpm.setKeyguardDisabled(admin, true) // only works without a screen lock (PIN/pattern)
            dpm.setStatusBarDisabled(admin, true)
            // Screen off after 30 minutes, also on the stand: a screen (and camera) on all night made the
            // phone hot. No lock screen in kiosk mode, so the power button goes straight back to G-Track.
            dpm.setGlobalSetting(admin, Settings.Global.STAY_ON_WHILE_PLUGGED_IN, "0")
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) {
                dpm.setSystemSetting(admin, Settings.System.SCREEN_OFF_TIMEOUT, SCREEN_OFF_MS)
            }
            dpm.setPermissionGrantState(
                admin, context.packageName, Manifest.permission.CAMERA,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED,
            )
            setHome(true)
            allowWifiSetup()
            lockVolume()
            if (!isLocked()) activity.startLockTask()
            wakeRemoteSupport(activity)
        }.onFailure { Log.w(TAG, "Entering kiosk mode failed", it) }
    }

    /**
     * TeamViewer Host drops every incoming session until its own screen has been opened once
     * since the phone started (seen on the Motorola edge 50 neo with Host 15.84; not caused by
     * kiosk mode). So once per boot G-Track opens Host and comes back a few seconds later.
     */
    private fun wakeRemoteSupport(activity: Activity) {
        val boot = Settings.Global.getInt(context.contentResolver, Settings.Global.BOOT_COUNT, -1)
        val prefs = context.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        if (boot < 0 || prefs.getInt(KEY_WOKEN_BOOT, -1) == boot) return
        val host = context.packageManager.getLaunchIntentForPackage(TEAMVIEWER_HOST) ?: return
        // Remember first: if anything below fails, it isn't retried in a loop.
        prefs.edit().putInt(KEY_WOKEN_BOOT, boot).apply()
        activity.startActivity(host.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_NO_ANIMATION))
        val back = Intent(context, activity.javaClass)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
        Handler(Looper.getMainLooper()).postDelayed(
            { runCatching { context.startActivity(back) }.onFailure { Log.w(TAG, "Back to G-Track failed", it) } },
            BACK_AFTER_MS,
        )
    }

    /**
     * Lets G-Track list and join Wi-Fi networks (KioskWifi): Android only shows network names to an
     * app with the location permission and with location switched on.
     */
    fun allowWifiSetup() {
        if (!isDeviceOwner) return
        runCatching {
            dpm.setPermissionGrantState(
                admin, context.packageName, Manifest.permission.ACCESS_FINE_LOCATION,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED,
            )
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) dpm.setLocationEnabled(admin, true)
        }.onFailure { Log.w(TAG, "Allowing Wi-Fi setup failed", it) }
    }

    /**
     * The scan sound plays at the notification volume: set it to maximum, out of silent/vibrate
     * mode, and keep staff from turning it down (volume keys do nothing while locked).
     */
    private fun lockVolume() {
        runCatching {
            dpm.clearUserRestriction(admin, UserManager.DISALLOW_ADJUST_VOLUME) // so the changes below apply
            val audio = context.getSystemService(AudioManager::class.java)
            runCatching { audio.ringerMode = AudioManager.RINGER_MODE_NORMAL }
            for (stream in listOf(AudioManager.STREAM_NOTIFICATION, AudioManager.STREAM_RING)) {
                audio.setStreamVolume(stream, audio.getStreamMaxVolume(stream), 0)
            }
            dpm.addUserRestriction(admin, UserManager.DISALLOW_ADJUST_VOLUME)
        }.onFailure { Log.w(TAG, "Locking the volume failed", it) }
    }

    /** Maintenance: the phone behaves normally again until kiosk mode is switched back on. */
    fun leave(activity: Activity?) {
        if (!isDeviceOwner) return
        runCatching {
            if (activity != null && isLocked()) activity.stopLockTask()
            setHome(false)
            dpm.clearUserRestriction(admin, UserManager.DISALLOW_ADJUST_VOLUME)
            dpm.setKeyguardDisabled(admin, false)
            dpm.setStatusBarDisabled(admin, false)
            dpm.setGlobalSetting(admin, Settings.Global.STAY_ON_WHILE_PLUGGED_IN, "0")
        }.onFailure { Log.w(TAG, "Leaving kiosk mode failed", it) }
    }

    /** Hand the phone back as a normal phone (G-Track can then be uninstalled). Not undoable
     *  without a factory reset. */
    fun removeDeviceOwner() {
        if (!isDeviceOwner) return
        leave(null)
        @Suppress("DEPRECATION")
        dpm.clearDeviceOwnerApp(context.packageName)
    }

    private fun isLocked(): Boolean =
        context.getSystemService(ActivityManager::class.java).lockTaskModeState !=
            ActivityManager.LOCK_TASK_MODE_NONE

    private fun setHome(on: Boolean) {
        context.packageManager.setComponentEnabledSetting(
            home,
            if (on) PackageManager.COMPONENT_ENABLED_STATE_ENABLED else PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
            PackageManager.DONT_KILL_APP,
        )
        if (on) {
            val filter = IntentFilter(Intent.ACTION_MAIN).apply {
                addCategory(Intent.CATEGORY_HOME)
                addCategory(Intent.CATEGORY_DEFAULT)
            }
            dpm.addPersistentPreferredActivity(admin, filter, home)
        } else {
            dpm.clearPackagePersistentPreferredActivities(admin, context.packageName)
        }
    }

    /** G-Track plus TeamViewer (Host, QuickSupport and their add-ons), so remote support can show
     *  its own screens while the phone is locked. */
    private fun allowedPackages(): Array<String> {
        val teamViewer = context.packageManager.getInstalledPackages(0)
            .map { it.packageName }
            .filter { it.startsWith(REMOTE_SUPPORT_PREFIX) }
        return (listOf(context.packageName) + teamViewer).distinct().toTypedArray()
    }

    companion object {
        private const val TAG = "Kiosk"
        private const val REMOTE_SUPPORT_PREFIX = "com.teamviewer."
        private const val TEAMVIEWER_HOST = "com.teamviewer.host.market"
        private const val PREFS = "kiosk"
        private const val KEY_WOKEN_BOOT = "teamviewer_woken_boot"
        private const val BACK_AFTER_MS = 3_000L
        private const val SCREEN_OFF_MS = "1800000" // 30 minutes
    }
}
