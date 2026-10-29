package com.softwaare.trackingnumber.ui.settings

import androidx.annotation.StringRes
import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.delivery.DeliveryResult
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.delivery.DesktopReceiverChannel
import com.softwaare.trackingnumber.orders.OrderClient
import com.softwaare.trackingnumber.orders.OrderResult
import com.softwaare.trackingnumber.settings.AppSettings
import com.softwaare.trackingnumber.settings.SettingsRepository
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.launch

class SettingsViewModel(
    private val repository: SettingsRepository,
    private val desktopChannel: DesktopReceiverChannel,
    private val orderClient: OrderClient,
    private val scheduler: DeliveryScheduler,
) : ViewModel() {

    /** Last persisted settings; null until loaded. The screen edits a local draft of it. */
    private val _saved = MutableStateFlow<AppSettings?>(null)
    val saved: StateFlow<AppSettings?> = _saved.asStateFlow()

    private val _status = MutableStateFlow<UiText?>(null)
    val status: StateFlow<UiText?> = _status.asStateFlow()

    private val _busy = MutableStateFlow(false)
    val busy: StateFlow<Boolean> = _busy.asStateFlow()

    init {
        viewModelScope.launch { repository.settings.collect { _saved.value = it } }
    }

    fun save(draft: AppSettings) {
        viewModelScope.launch {
            repository.save(draft)
            _saved.value = repository.current()
            _status.value = UiText.Res(R.string.settings_saved)
            // Scans waiting for a configured target can go out now.
            scheduler.enqueue()
        }
    }

    fun testDesktop(draft: AppSettings) = runTest(R.string.settings_desktop_test_ok) { desktopChannel.ping(draft) }

    /** Temporary check for step 2: loads the user's orders and reports how many arrived. */
    fun testOrders(draft: AppSettings) {
        if (_busy.value) return
        _busy.value = true
        viewModelScope.launch {
            _status.value = when (val result = orderClient.recentOrders(draft)) {
                is OrderResult.Ok -> UiText.Res(R.string.orders_loaded, result.value.orders.size)
                is OrderResult.Error -> result.message
            }
            _busy.value = false
        }
    }

    fun statusShown() {
        _status.value = null
    }

    private fun runTest(@StringRes successMessage: Int, block: suspend () -> DeliveryResult) {
        if (_busy.value) return
        _busy.value = true
        viewModelScope.launch {
            _status.value = when (val result = block()) {
                DeliveryResult.Success -> UiText.Res(successMessage)
                // Technical errors from the delivery code stay untranslated.
                is DeliveryResult.Failure -> UiText.Raw(result.reason)
            }
            _busy.value = false
        }
    }

    companion object {
        val Factory = viewModelFactory {
            initializer {
                val c = (this[APPLICATION_KEY] as TrackingApp).container
                SettingsViewModel(c.settingsRepository, c.desktopChannel, c.orderClient, c.deliveryScheduler)
            }
        }
    }
}
