package com.softwaare.trackingnumber.ui.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.delivery.DeliveryResult
import com.softwaare.trackingnumber.delivery.DesktopReceiverChannel
import com.softwaare.trackingnumber.settings.AppSettings
import com.softwaare.trackingnumber.settings.SettingsRepository
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

/**
 * Settings are read-only except the device name: the connection comes from the pairing QR code
 * (scan tab), so it can't be broken by typing.
 */
class SettingsViewModel(
    private val repository: SettingsRepository,
    private val desktopChannel: DesktopReceiverChannel,
) : ViewModel() {

    /** Current settings; null until loaded. Updates by itself after pairing. */
    private val _saved = MutableStateFlow<AppSettings?>(null)
    val saved: StateFlow<AppSettings?> = _saved.asStateFlow()

    private val _status = MutableStateFlow<UiText?>(null)
    val status: StateFlow<UiText?> = _status.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    private var saveDeviceName: Job? = null

    init {
        viewModelScope.launch { repository.settings.collect { _saved.value = it } }
    }

    /** Saved automatically shortly after typing stops, so Settings needs no save button. */
    fun updateDeviceName(name: String) {
        saveDeviceName?.cancel()
        saveDeviceName = viewModelScope.launch {
            delay(DEVICE_NAME_SAVE_DELAY_MS)
            repository.save(repository.current().copy(deviceName = name))
        }
    }

    /** "E-Mail manuell prüfen": on = ask before every customer email, off = send automatically. */
    fun setMailManualReview(on: Boolean) {
        viewModelScope.launch { repository.save(repository.current().copy(mailManualReview = on)) }
    }

    /** Stand-ins ("optional" in G-Track Desktop): show the Galaxus parcel mode or not. */
    fun setGalaxusEnabled(on: Boolean) {
        viewModelScope.launch { repository.save(repository.current().copy(galaxusEnabled = on)) }
    }

    fun testConnection() {
        val settings = _saved.value ?: return
        if (_busy.value) return
        _busy.value = true
        viewModelScope.launch {
            _status.value = when (val result = desktopChannel.ping(settings)) {
                DeliveryResult.Success -> UiText.Res(R.string.settings_desktop_test_ok)
                // Technical errors from the delivery code stay untranslated.
                is DeliveryResult.Failure -> UiText.Raw(result.reason)
            }
            _busy.value = false
        }
    }

    fun statusShown() {
        _status.value = null
    }

    companion object {
        private const val DEVICE_NAME_SAVE_DELAY_MS = 600L

        val Factory = viewModelFactory {
            initializer {
                val c = (this[APPLICATION_KEY] as TrackingApp).container
                SettingsViewModel(c.settingsRepository, c.desktopChannel)
            }
        }
    }
}
