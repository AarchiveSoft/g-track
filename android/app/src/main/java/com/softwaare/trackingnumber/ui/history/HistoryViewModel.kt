package com.softwaare.trackingnumber.ui.history

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.orders.MailStatus
import com.softwaare.trackingnumber.orders.OrderClient
import com.softwaare.trackingnumber.orders.OrderResult
import com.softwaare.trackingnumber.settings.SettingsRepository
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.first
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

class HistoryViewModel(
    private val scans: ScanRepository,
    private val scheduler: DeliveryScheduler,
    private val settings: SettingsRepository,
    private val orderClient: OrderClient,
) : ViewModel() {

    val items: StateFlow<List<ScanEntity>> =
        scans.observeAll().stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    /** Paired with a personal or location code: unassigned scans can be assigned from History. */
    val canAssign: StateFlow<Boolean> = settings.settings.map { it.hasOrderScope }
        .stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), false)

    /** Scan whose undo is running (its button shows progress, others stay usable). */
    private val _undoing = MutableStateFlow<Long?>(null)
    val undoing: StateFlow<Long?> = _undoing.asStateFlow()

    private val _message = MutableStateFlow<UiText?>(null)
    val message: StateFlow<UiText?> = _message.asStateFlow()

    /**
     * Scans whose number is no longer in their order: overwritten in the ERP (an order that was
     * open there got saved). Found by [checkAssignments]; only kept in memory, checked again on
     * every visit to History.
     */
    private val _lost = MutableStateFlow<Set<Long>>(emptySet())
    val lost: StateFlow<Set<Long>> = _lost.asStateFlow()

    /**
     * Customer email per scan id, for assigned scans (from the same check as [lost]). Only pending
     * ones can be cancelled ([cancelMail]). Missing = no answer from the server yet.
     */
    private val _mail = MutableStateFlow<Map<Long, MailStatus>>(emptyMap())
    val mail: StateFlow<Map<Long, MailStatus>> = _mail.asStateFlow()

    /** Scan whose email is being cancelled. */
    private val _cancellingMail = MutableStateFlow<Long?>(null)
    val cancellingMail: StateFlow<Long?> = _cancellingMail.asStateFlow()

    /** True while a pull-to-refresh is running (the spinner at the top of the list). */
    private val _refreshing = MutableStateFlow(false)
    val refreshing: StateFlow<Boolean> = _refreshing.asStateFlow()

    /** Asks the server whether recent assignments are still in the ERP. Called when History opens. */
    fun checkAssignments() {
        viewModelScope.launch { check() }
    }

    /** Pull to refresh: the same check, with the spinner shown until the server has answered. */
    fun refresh() {
        if (_refreshing.value) return
        _refreshing.value = true
        viewModelScope.launch {
            try {
                check()
            } finally {
                _refreshing.value = false
            }
        }
    }

    private suspend fun check() {
        val current = settings.current()
        if (!current.isPaired) return
        val since = System.currentTimeMillis() - CHECK_WINDOW_MS
        val assigned = scans.observeAll().first()
            .filter { it.assignedOrder != null && (it.assignedAt ?: 0) >= since }
            .take(MAX_CHECKED)
        if (assigned.isEmpty()) {
            _lost.value = emptySet()
            return
        }
        val result = orderClient.check(current, assigned.map { it.assignedOrder!! to it.trackingNumber })
        // Server unreachable: keep the previous state silently, History still works.
        if (result !is OrderResult.Ok) return
        val missing = result.value.filter { it.isMissing }.map { it.orderNumber to it.trackingNumber }.toSet()
        _lost.value = assigned.filter { (it.assignedOrder to it.trackingNumber) in missing }.map { it.id }.toSet()
        val mailByPair = result.value.associate { (it.orderNumber to it.trackingNumber) to it.mail }
        _mail.value = assigned.mapNotNull { scan ->
            mailByPair[scan.assignedOrder to scan.trackingNumber]?.let { scan.id to it }
        }.toMap()
    }

    /** "Mail stoppen": the customer email of this scan is not sent. */
    fun cancelMail(scan: ScanEntity) {
        val order = scan.assignedOrder ?: return
        if (_cancellingMail.value != null) return
        _cancellingMail.value = scan.id
        viewModelScope.launch {
            when (val result = orderClient.cancelMail(settings.current(), order, scan.trackingNumber)) {
                is OrderResult.Ok -> _mail.value = _mail.value + (scan.id to result.value)
                // E.g. "already sent": the server's message says so.
                is OrderResult.Error -> _message.value = result.message
            }
            _cancellingMail.value = null
        }
    }

    /** "Erneut zuordnen": writes the number into the same order again. */
    fun reassign(scan: ScanEntity) {
        val order = scan.assignedOrder ?: return
        if (_undoing.value != null) return
        _undoing.value = scan.id
        viewModelScope.launch {
            val result = orderClient.reassign(
                settings.current(), order, scan.assignedAddressId.orEmpty(), scan.trackingNumber,
            )
            _message.value = when (result) {
                is OrderResult.Ok -> {
                    _lost.value = _lost.value - scan.id
                    UiText.Res(R.string.history_reassigned, scan.trackingNumber, order)
                }
                is OrderResult.Error -> result.message
            }
            _undoing.value = null
        }
    }

    /** "Verwerfen": accept that it's gone from the ERP and forget the assignment here too. */
    fun forgetAssignment(scan: ScanEntity) {
        viewModelScope.launch {
            scans.setAssignment(scan.id, null)
            _lost.value = _lost.value - scan.id
        }
    }

    fun sendAgain(scan: ScanEntity) {
        viewModelScope.launch {
            scans.requeue(scan)
            scheduler.enqueue()
        }
    }

    fun delete(scan: ScanEntity) {
        viewModelScope.launch { scans.delete(scan) }
    }

    /** "Rückgängig": removes the number from the order in the ERP, then forgets the assignment here. */
    fun unassign(scan: ScanEntity) {
        val order = scan.assignedOrder ?: return
        if (_undoing.value != null) return
        _undoing.value = scan.id
        viewModelScope.launch {
            val result = orderClient.unassign(
                settings.current(), order, scan.assignedAddressId.orEmpty(), scan.trackingNumber,
            )
            _message.value = when (result) {
                is OrderResult.Ok -> {
                    // "not_assigned": the number wasn't (or no longer) in the order, e.g. removed by
                    // hand in the ERP or assigned in test mode. Either way it's not there now.
                    scans.setAssignment(scan.id, null)
                    _lost.value = _lost.value - scan.id
                    _mail.value = _mail.value - scan.id  // the undo cancelled a pending email
                    if (result.value.dryRun) UiText.Res(R.string.history_unassigned_test, order)
                    else UiText.Res(R.string.history_unassigned, scan.trackingNumber, order)
                }
                is OrderResult.Error -> result.message
            }
            _undoing.value = null
        }
    }

    fun messageShown() {
        _message.value = null
    }

    companion object {
        /** Only recent assignments are checked; older ones are settled. */
        private const val CHECK_WINDOW_MS = 14L * 24 * 60 * 60 * 1000
        private const val MAX_CHECKED = 100

        val Factory = viewModelFactory {
            initializer {
                val c = (this[APPLICATION_KEY] as TrackingApp).container
                HistoryViewModel(c.scanRepository, c.deliveryScheduler, c.settingsRepository, c.orderClient)
            }
        }
    }
}
