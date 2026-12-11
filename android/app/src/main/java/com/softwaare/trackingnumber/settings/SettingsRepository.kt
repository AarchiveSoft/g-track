package com.softwaare.trackingnumber.settings

import android.content.Context
import androidx.datastore.core.DataStore
import androidx.datastore.preferences.core.MutablePreferences
import androidx.datastore.preferences.core.Preferences
import androidx.datastore.preferences.core.booleanPreferencesKey
import androidx.datastore.preferences.core.edit
import androidx.datastore.preferences.core.intPreferencesKey
import androidx.datastore.preferences.core.stringPreferencesKey
import androidx.datastore.preferences.preferencesDataStore
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map


data class AppSettings(
    /** Shown on the desktop / in emails to tell devices apart. Blank = phone model. */
    val deviceName: String = "",
    val confirmBeforeSending: Boolean = true,

    // Primary channel: desktop receiver (desktop-receiver/ReceiveTrackingNumbers.ps1)
    val desktopEnabled: Boolean = true,
    val desktopHost: String = "",
    val desktopPort: Int = 8765,
    val desktopToken: String = "",
    /** Name of the G-Track Desktop machine from the pairing code (e.g. "SERVER01"), for display. */
    val desktopName: String = "",
    val userLogin: String = "",
    val userName: String = "",
    // Set instead of the user on a shared device paired to a stock location (e.g. "2" / "Zürich").
    val locationId: String = "",
    val locationName: String = "",
    /** On: ask before every customer email. Off: send automatically (can be stopped in History). */
    val mailManualReview: Boolean = false,
    /** Galaxus parcels as G-Track Desktop last reported: "always", "optional" or "". */
    val galaxusAccess: String = "",
    /** The person's own switch, only used with "optional" (stand-ins). */
    val galaxusEnabled: Boolean = false,
    /** Kiosk phones (G-Track is device owner): locked to G-Track. Off = maintenance. */
    val kioskEnabled: Boolean = false,
    /** Admin PIN that leaves kiosk mode, as KioskPin.hash; blank = not set up yet. */
    val kioskPinHash: String = "",
) {
    /** Show the Galaxus parcel mode on the order screen. */
    val galaxusAvailable: Boolean
        get() = galaxusAccess == "always" || (galaxusAccess == "optional" && galaxusEnabled)

    /** Paired with a personal or a location code: scans go through the order list. */
    val hasOrderScope: Boolean get() = userLogin.isNotBlank() || locationId.isNotBlank()

    /** A pairing code was scanned at some point (host and token are set). */
    val isPaired: Boolean get() = desktopHost.isNotBlank() && desktopToken.isNotBlank()
}

private val Context.dataStore: DataStore<Preferences> by preferencesDataStore(name = "settings")

class SettingsRepository(context: Context) {

    private val store = context.applicationContext.dataStore

    val settings: Flow<AppSettings> = store.data.map(::read)

    suspend fun current(): AppSettings = settings.first()

    suspend fun save(settings: AppSettings) {
        store.edit { write(it, settings) }
    }

    private object Keys {
        val deviceName = stringPreferencesKey("device_name")
        val confirmBeforeSending = booleanPreferencesKey("confirm_before_sending")
        val desktopEnabled = booleanPreferencesKey("desktop_enabled")
        val desktopHost = stringPreferencesKey("desktop_host")
        val desktopPort = intPreferencesKey("desktop_port")
        val desktopToken = stringPreferencesKey("desktop_token")
        val desktopName = stringPreferencesKey("desktop_name")
        val userLogin = stringPreferencesKey("user_login")
        val userName = stringPreferencesKey("user_name")
        val locationId = stringPreferencesKey("location_id")
        val locationName = stringPreferencesKey("location_name")
        val mailManualReview = booleanPreferencesKey("mail_manual_review")
        val galaxusAccess = stringPreferencesKey("galaxus_access")
        val galaxusEnabled = booleanPreferencesKey("galaxus_enabled")
        val kioskEnabled = booleanPreferencesKey("kiosk_enabled")
        val kioskPinHash = stringPreferencesKey("kiosk_pin_hash")
    }

    private fun read(p: Preferences): AppSettings {
        val d = AppSettings()
        return AppSettings(
            deviceName = p[Keys.deviceName] ?: d.deviceName,
            confirmBeforeSending = p[Keys.confirmBeforeSending] ?: d.confirmBeforeSending,
            desktopEnabled = p[Keys.desktopEnabled] ?: d.desktopEnabled,
            desktopHost = p[Keys.desktopHost] ?: d.desktopHost,
            desktopPort = p[Keys.desktopPort] ?: d.desktopPort,
            desktopToken = p[Keys.desktopToken] ?: d.desktopToken,
            desktopName = p[Keys.desktopName] ?: d.desktopName,
            userLogin = p[Keys.userLogin] ?: d.userLogin,
            userName = p[Keys.userName] ?: d.userName,
            locationId = p[Keys.locationId] ?: d.locationId,
            locationName = p[Keys.locationName] ?: d.locationName,
            mailManualReview = p[Keys.mailManualReview] ?: d.mailManualReview,
            galaxusAccess = p[Keys.galaxusAccess] ?: d.galaxusAccess,
            galaxusEnabled = p[Keys.galaxusEnabled] ?: d.galaxusEnabled,
            kioskEnabled = p[Keys.kioskEnabled] ?: d.kioskEnabled,
            kioskPinHash = p[Keys.kioskPinHash] ?: d.kioskPinHash,
        )
    }

    private fun write(p: MutablePreferences, s: AppSettings) {
        p[Keys.deviceName] = s.deviceName.trim()
        p[Keys.confirmBeforeSending] = s.confirmBeforeSending
        p[Keys.desktopEnabled] = s.desktopEnabled
        p[Keys.desktopHost] = s.desktopHost.trim()
        p[Keys.desktopPort] = s.desktopPort
        p[Keys.desktopToken] = s.desktopToken.trim()
        p[Keys.desktopName] = s.desktopName.trim()
        p[Keys.userLogin] = s.userLogin.trim()
        p[Keys.userName] = s.userName.trim()
        p[Keys.locationId] = s.locationId.trim()
        p[Keys.locationName] = s.locationName.trim()
        p[Keys.mailManualReview] = s.mailManualReview
        p[Keys.galaxusAccess] = s.galaxusAccess
        p[Keys.galaxusEnabled] = s.galaxusEnabled
        p[Keys.kioskEnabled] = s.kioskEnabled
        p[Keys.kioskPinHash] = s.kioskPinHash
    }
}
