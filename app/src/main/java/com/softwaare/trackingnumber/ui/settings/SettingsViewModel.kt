package com.softwaare.trackingnumber.ui.settings

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.delivery.DeliveryResult
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.delivery.DesktopReceiverChannel
import com.softwaare.trackingnumber.delivery.EmailChannel
import com.softwaare.trackingnumber.settings.AppSettings
import com.softwaare.trackingnumber.settings.SettingsRepository
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class SettingsViewModel(
    private val repository: SettingsRepository,
    private val desktopChannel: DesktopReceiverChannel,
    private val emailChannel: EmailChannel,
    private val scheduler: DeliveryScheduler,
) : ViewModel() {

    /** Last persisted settings; null until loaded. The screen edits a local draft of it. */
    private val _saved = MutableStateFlow<AppSettings?>(null)
    val saved: StateFlow<AppSettings?> = _saved.asStateFlow()

    private val _status = MutableStateFlow<String?>(null)
    val status: StateFlow<String?> = _status.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    init {
        viewModelScope.launch { _saved.value = repository.current() }
    }

    fun save(draft: AppSettings) {
        viewModelScope.launch {
            repository.save(draft)
            _saved.value = repository.current()
            _status.value = "Saved"
            // Scans waiting for a configured target can go out now.
            scheduler.enqueue()
        }
    }

    fun testDesktop(draft: AppSettings) = runTest("Desktop") { desktopChannel.ping(draft) }

    fun testEmail(draft: AppSettings) = runTest("Email") {
        if (!emailChannel.isConfigured(draft.copy(emailEnabled = true))) {
            DeliveryResult.Failure("SMTP server, sender and recipient are required")
        } else {
            emailChannel.sendTest(draft)
        }
    }

    fun statusShown() {
        _status.value = null
    }

    private fun runTest(name: String, block: suspend () -> DeliveryResult) {
        if (_busy.value) return
        _busy.value = true
        viewModelScope.launch {
            _status.value = when (val result = block()) {
                DeliveryResult.Success -> "$name test OK"
                is DeliveryResult.Failure -> result.reason
            }
            _busy.value = false
        }
    }

    companion object {
        val Factory = viewModelFactory {
            initializer {
                val c = (this[APPLICATION_KEY] as TrackingApp).container
                SettingsViewModel(c.settingsRepository, c.desktopChannel, c.emailChannel, c.deliveryScheduler)
            }
        }
    }
}
