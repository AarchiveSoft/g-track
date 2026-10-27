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

enum class SmtpSecurity { NONE, STARTTLS, SSL }

data class AppSettings(
    /** Shown on the desktop / in emails to tell devices apart. Blank = phone model. */
    val deviceName: String = "",
    val confirmBeforeSending: Boolean = true,

    // Primary channel: desktop receiver (desktop-receiver/ReceiveTrackingNumbers.ps1)
    val desktopEnabled: Boolean = true,
    val desktopHost: String = "",
    val desktopPort: Int = 8765,
    val desktopToken: String = "",

    // Fallback channel: email via SMTP
    val emailEnabled: Boolean = true,
    val smtpHost: String = "",
    val smtpPort: Int = 587,
    val smtpSecurity: SmtpSecurity = SmtpSecurity.STARTTLS,
    val smtpUser: String = "",
    // TODO: move secrets to Android Keystore-backed storage before production use.
    val smtpPassword: String = "",
    val emailFrom: String = "",
    val emailTo: String = "",
)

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
        val emailEnabled = booleanPreferencesKey("email_enabled")
        val smtpHost = stringPreferencesKey("smtp_host")
        val smtpPort = intPreferencesKey("smtp_port")
        val smtpSecurity = stringPreferencesKey("smtp_security")
        val smtpUser = stringPreferencesKey("smtp_user")
        val smtpPassword = stringPreferencesKey("smtp_password")
        val emailFrom = stringPreferencesKey("email_from")
        val emailTo = stringPreferencesKey("email_to")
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
            emailEnabled = p[Keys.emailEnabled] ?: d.emailEnabled,
            smtpHost = p[Keys.smtpHost] ?: d.smtpHost,
            smtpPort = p[Keys.smtpPort] ?: d.smtpPort,
            smtpSecurity = p[Keys.smtpSecurity]
                ?.let { runCatching { SmtpSecurity.valueOf(it) }.getOrNull() } ?: d.smtpSecurity,
            smtpUser = p[Keys.smtpUser] ?: d.smtpUser,
            smtpPassword = p[Keys.smtpPassword] ?: d.smtpPassword,
            emailFrom = p[Keys.emailFrom] ?: d.emailFrom,
            emailTo = p[Keys.emailTo] ?: d.emailTo,
        )
    }

    private fun write(p: MutablePreferences, s: AppSettings) {
        p[Keys.deviceName] = s.deviceName.trim()
        p[Keys.confirmBeforeSending] = s.confirmBeforeSending
        p[Keys.desktopEnabled] = s.desktopEnabled
        p[Keys.desktopHost] = s.desktopHost.trim()
        p[Keys.desktopPort] = s.desktopPort
        p[Keys.desktopToken] = s.desktopToken.trim()
        p[Keys.emailEnabled] = s.emailEnabled
        p[Keys.smtpHost] = s.smtpHost.trim()
        p[Keys.smtpPort] = s.smtpPort
        p[Keys.smtpSecurity] = s.smtpSecurity.name
        p[Keys.smtpUser] = s.smtpUser.trim()
        p[Keys.smtpPassword] = s.smtpPassword
        p[Keys.emailFrom] = s.emailFrom.trim()
        p[Keys.emailTo] = s.emailTo.trim()
    }
}
