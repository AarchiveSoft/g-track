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
import android.os.Build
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
            dpm.setGlobalSetting(admin, Settings.Global.STAY_ON_WHILE_PLUGGED_IN, STAY_ON_ANY_CHARGER)
            dpm.setPermissionGrantState(
                admin, context.packageName, Manifest.permission.CAMERA,
                DevicePolicyManager.PERMISSION_GRANT_STATE_GRANTED,
            )
            setHome(true)
            if (!isLocked()) activity.startLockTask()
        }.onFailure { Log.w(TAG, "Entering kiosk mode failed", it) }
    }

    /** Maintenance: the phone behaves normally again until kiosk mode is switched back on. */
    fun leave(activity: Activity?) {
        if (!isDeviceOwner) return
        runCatching {
            if (activity != null && isLocked()) activity.stopLockTask()
            setHome(false)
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
        /** BatteryManager.BATTERY_PLUGGED_AC | _USB | _WIRELESS: the magnetic stand charges wirelessly. */
        private const val STAY_ON_ANY_CHARGER = "7"
    }
}
