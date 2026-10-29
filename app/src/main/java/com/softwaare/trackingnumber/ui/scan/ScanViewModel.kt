package com.softwaare.trackingnumber.ui.scan

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.google.mlkit.vision.barcode.common.Barcode
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.orders.OrderClient
import com.softwaare.trackingnumber.orders.OrderResult
import com.softwaare.trackingnumber.orders.OrderSummary
import com.softwaare.trackingnumber.scan.PairingInfo
import com.softwaare.trackingnumber.scan.PairingLink
import com.softwaare.trackingnumber.scan.ParsedTrackingNumber
import com.softwaare.trackingnumber.scan.TrackingNumberParser
import com.softwaare.trackingnumber.scan.barcodeFormatName
import com.softwaare.trackingnumber.settings.SettingsRepository
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicBoolean

/** The order list shown on the scan card. */
sealed interface OrdersState {
    /** No personal user paired: the card keeps the old "Senden" flow. */
    data object NotPaired : OrdersState
    data object Loading : OrdersState
    data class Loaded(val orders: List<OrderSummary>) : OrdersState
    data class Failed(val message: UiText) : OrdersState
}

data class ScanCandidate(
    val parsed: ParsedTrackingNumber,
    val barcodeFormat: String,
    /** Most recent earlier scan of the same number, if any (duplicate warning). */
    val previous: ScanEntity?,
    val orders: OrdersState = OrdersState.NotPaired,
    val selected: OrderSummary? = null,
    /** True while the assignment request is running (disables the button). */
    val assigning: Boolean = false,
)

data class ScanUiState(
    val candidate: ScanCandidate? = null,
    val showManualEntry: Boolean = false,
    val torchOn: Boolean = false,
    val message: UiText? = null,
    val pairing: PairingInfo? = null,
)

class ScanViewModel(
    private val scans: ScanRepository,
    private val settings: SettingsRepository,
    private val scheduler: DeliveryScheduler,
    private val orderClient: OrderClient,
) : ViewModel() {

    private val _uiState = MutableStateFlow(ScanUiState())
    val uiState: StateFlow<ScanUiState> = _uiState.asStateFlow()

    private val evaluating = AtomicBoolean(false)

    // Only touched on the main thread (viewModelScope).
    private var lastHandledNumber: String? = null
    private var lastHandledAt = 0L

    /** Called from the camera analysis thread for every frame that contains barcodes. */
    fun onBarcodesDetected(barcodes: List<Barcode>) {
        val state = _uiState.value
        if (state.candidate != null || state.showManualEntry || state.pairing != null) return

        barcodes.firstNotNullOfOrNull { it.rawValue?.let(PairingLink::parse) }?.let{
            info ->
            _uiState.update { it.copy(pairing = info) }
            return
        }

        val (barcode, parsed) = barcodes.firstNotNullOfOrNull { barcode ->
            barcode.rawValue?.let(TrackingNumberParser::parse)?.let { barcode to it }
        } ?: return

        if (!evaluating.compareAndSet(false, true)) return
        viewModelScope.launch {
            try {
                evaluate(parsed, barcodeFormatName(barcode.format))
            } finally {
                evaluating.set(false)
            }
        }
    }

    /** @return false if the text is not a plausible tracking number. */
    fun submitManual(text: String): Boolean {
        val parsed = TrackingNumberParser.parse(text, lenient = true) ?: return false
        _uiState.update { it.copy(showManualEntry = false) }
        lastHandledNumber = null
        viewModelScope.launch { evaluate(parsed, "MANUAL") }
        return true
    }

    fun confirm() {
        val candidate = _uiState.value.candidate ?: return
        viewModelScope.launch { submit(candidate) }
    }

    /** Tapping an order selects it; tapping it again deselects. */
    fun selectOrder(order: OrderSummary) = updateCandidate { candidate ->
        candidate.copy(selected = if (candidate.selected == order) null else order)
    }

    fun retryOrders() {
        val candidate = _uiState.value.candidate ?: return
        updateCandidate { it.copy(orders = OrdersState.Loading) }
        viewModelScope.launch { loadOrders(candidate.parsed.trackingNumber) }
    }

    /** Writes the tracking number into the selected order (via G-Track Desktop). */
    fun assign() {
        val candidate = _uiState.value.candidate ?: return
        val order = candidate.selected ?: return
        if (candidate.assigning) return
        updateCandidate { it.copy(assigning = true) }
        viewModelScope.launch {
            val number = candidate.parsed.trackingNumber
            when (val result = orderClient.assign(settings.current(), order, number)) {
                is OrderResult.Ok -> {
                    // Also keep the scan locally (History) and log it on the PC, as before.
                    scans.add(candidate.parsed, candidate.barcodeFormat)
                    scheduler.enqueue()
                    rememberHandled(number)
                    val outcome = result.value
                    val message = when {
                        outcome.status == "already" -> UiText.Res(R.string.scan_already_in_order, order.orderNumber)
                        outcome.dryRun -> UiText.Res(R.string.scan_assigned_test, order.orderNumber)
                        else -> UiText.Res(R.string.scan_assigned, number, order.orderNumber, order.displayName)
                    }
                    _uiState.update { it.copy(candidate = null, message = message) }
                }
                // Keep the card open so the user can retry or choose "Später".
                is OrderResult.Error -> {
                    updateCandidate { it.copy(assigning = false) }
                    _uiState.update { it.copy(message = result.message) }
                }
            }
        }
    }

    /** Server unreachable or order not in the list: keep the scan and assign it later. */
    fun assignLater() {
        val candidate = _uiState.value.candidate ?: return
        viewModelScope.launch {
            submit(candidate, UiText.Res(R.string.scan_saved_for_later, candidate.parsed.trackingNumber))
        }
    }

    fun dismiss() {
        _uiState.value.candidate?.let { rememberHandled(it.parsed.trackingNumber) }
        _uiState.update { it.copy(candidate = null) }
    }

    fun setManualEntryVisible(visible: Boolean) = _uiState.update { it.copy(showManualEntry = visible) }

    fun toggleTorch() = _uiState.update { it.copy(torchOn = !it.torchOn) }

    fun messageShown() = _uiState.update { it.copy(message = null) }

    private suspend fun evaluate(parsed: ParsedTrackingNumber, format: String) {
        // The label usually stays in view after sending; don't pop the same number up again immediately.
        if (parsed.trackingNumber == lastHandledNumber &&
            System.currentTimeMillis() - lastHandledAt < SAME_CODE_COOLDOWN_MS
        ) return

        val current = settings.current()
        val candidate = ScanCandidate(parsed, format, scans.latestFor(parsed.trackingNumber))
        when {
            // Personal user paired: always show the card, the user has to pick an order.
            current.userLogin.isNotBlank() -> {
                _uiState.update { it.copy(candidate = candidate.copy(orders = OrdersState.Loading)) }
                loadOrders(parsed.trackingNumber)
            }
            !current.confirmBeforeSending && candidate.previous == null -> submit(candidate)
            else -> _uiState.update { it.copy(candidate = candidate) }
        }
    }

    private suspend fun loadOrders(trackingNumber: String) {
        val orders = when (val result = orderClient.recentOrders(settings.current())) {
            is OrderResult.Ok -> OrdersState.Loaded(result.value)
            is OrderResult.Error -> OrdersState.Failed(result.message)
        }
        // The user may have dismissed the card (or scanned another number) while we waited.
        updateCandidate(trackingNumber) { it.copy(orders = orders) }
    }

    private suspend fun submit(
        candidate: ScanCandidate,
        message: UiText = UiText.Res(R.string.scan_queued, candidate.parsed.trackingNumber),
    ) {
        scans.add(candidate.parsed, candidate.barcodeFormat)
        scheduler.enqueue()
        rememberHandled(candidate.parsed.trackingNumber)
        _uiState.update { it.copy(candidate = null, message = message) }
    }

    /** Changes the open card, but only if it still shows [trackingNumber] (default: whatever is open). */
    private fun updateCandidate(
        trackingNumber: String? = null,
        change: (ScanCandidate) -> ScanCandidate,
    ) = _uiState.update { state ->
        val candidate = state.candidate
        if (candidate == null || (trackingNumber != null && candidate.parsed.trackingNumber != trackingNumber)) state
        else state.copy(candidate = change(candidate))
    }

    fun confirmPairing() {
        val pairing = _uiState.value.pairing ?: return
        viewModelScope.launch {
            settings.save(
                settings.current().copy(
                    desktopEnabled = true,
                    desktopHost = pairing.host,
                    desktopPort = pairing.port,
                    desktopToken = pairing.token,
                    userLogin = pairing.user,
                    userName = pairing.userName
                )
            )
            scheduler.enqueue()
            _uiState.update {
                it.copy(pairing = null, message = UiText.Res(R.string.scan_paired, pairing.pcName))
            }
        }
    }

    fun dismissPairing() = _uiState.update { it.copy(pairing = null) }

    private fun rememberHandled(number: String) {
        lastHandledNumber = number
        lastHandledAt = System.currentTimeMillis()
    }

    companion object {
        private const val SAME_CODE_COOLDOWN_MS = 5_000L

        val Factory = viewModelFactory {
            initializer {
                val container = (this[APPLICATION_KEY] as TrackingApp).container
                ScanViewModel(
                    container.scanRepository, container.settingsRepository, container.deliveryScheduler,
                    container.orderClient,
                )
            }
        }
    }
}
