package com.softwaare.trackingnumber.ui.scan

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.google.mlkit.vision.barcode.common.Barcode
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.data.Assignment
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.orders.LocationOption
import com.softwaare.trackingnumber.orders.MailState
import com.softwaare.trackingnumber.orders.OrderClient
import com.softwaare.trackingnumber.orders.OrderResult
import com.softwaare.trackingnumber.orders.OrderSummary
import com.softwaare.trackingnumber.orders.ParcelOrder
import com.softwaare.trackingnumber.scan.Carrier
import com.softwaare.trackingnumber.scan.PairingInfo
import com.softwaare.trackingnumber.scan.PairingLink
import com.softwaare.trackingnumber.scan.ParsedTrackingNumber
import com.softwaare.trackingnumber.scan.TrackingNumberParser
import com.softwaare.trackingnumber.scan.barcodeFormatName
import com.softwaare.trackingnumber.settings.SettingsRepository
import com.softwaare.trackingnumber.ui.UiText
import kotlinx.coroutines.Job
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

/** What tapping "Zuordnen" does about the customer email. */
enum class MailPrompt {
    /** Just assign: emails are off, not possible for this order, or sent automatically. */
    NONE,
    /** "E-Mail manuell prüfen" is on: ask whether to send it. */
    ASK,
    /** An email would be sent, but the customer has no address: warn first. */
    NO_EMAIL,
}

/** One typed order number of a Galaxus parcel; [check] null = the server is still checking it. */
data class ParcelEntry(val orderNumber: String, val check: ParcelOrder? = null)

data class ScanCandidate(
    val parsed: ParsedTrackingNumber,
    val barcodeFormat: String,
    /** Most recent earlier scan of the same number, if any (duplicate warning). */
    val previous: ScanEntity?,
    val orders: OrdersState = OrdersState.NotPaired,
    val selected: OrderSummary? = null,
    /** True while the assignment request is running (disables the button). */
    val assigning: Boolean = false,
    /** Which list is shown: null = "Meine Aufträge", otherwise that stock location's orders. */
    val scopeLocation: LocationOption? = null,
    /** Locations this phone may switch to; empty on shared (location-paired) phones → no chips. */
    val availableLocations: List<LocationOption> = emptyList(),
    /** Set when assigning a scan from History ("assign later"): update that row, don't add a new one. */
    val existingScanId: Long? = null,
    /** Whether the server sends customer emails (from the order list). */
    val mail: MailState = MailState(),
    /** "E-Mail manuell prüfen" is on and the server sends emails: ask before assigning. */
    val askAboutMail: Boolean = false,
    /** This person may use Galaxus parcels (G-Track Desktop + the switch in Settings). */
    val galaxusAvailable: Boolean = false,
    /** Showing the Galaxus parcel entry instead of the order list. */
    val galaxusMode: Boolean = false,
    /** Typed order numbers of the parcel, in the order entered. */
    val parcel: List<ParcelEntry> = emptyList(),
    /** The last check request failed (server unreachable etc.). */
    val parcelError: UiText? = null,
) {
    /** Every entered order was checked and is fine: the parcel can be assigned. */
    val parcelReady: Boolean
        get() = parcel.isNotEmpty() && parcelError == null && parcel.all { it.check?.ok == true }

    /** For the selected order; the screen shows the matching dialog before calling assign(). */
    val mailPrompt: MailPrompt
        get() {
            val orderMail = selected?.mail
            return when {
                selected == null || !mail.enabled -> MailPrompt.NONE
                orderMail?.noEmail == true -> MailPrompt.NO_EMAIL
                orderMail?.possible == false -> MailPrompt.NONE  // e.g. DPD Comfort: no email anyway
                askAboutMail -> MailPrompt.ASK
                else -> MailPrompt.NONE
            }
        }
}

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

    // The running Galaxus parcel check; a newer list replaces it.
    private var parcelCheck: Job? = null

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
        viewModelScope.launch { loadOrders(candidate.parsed.trackingNumber, candidate.scopeLocation?.id) }
    }

    /** The chips: null = my orders, otherwise a stock location's orders (e.g. saved for a colleague). */
    fun selectScope(location: LocationOption?) {
        val candidate = _uiState.value.candidate ?: return
        if (candidate.scopeLocation == location) return
        // A selection from the other list would be confusing (and possibly invisible), so drop it.
        updateCandidate { it.copy(scopeLocation = location, orders = OrdersState.Loading, selected = null) }
        viewModelScope.launch { loadOrders(candidate.parsed.trackingNumber, location?.id) }
    }

    /**
     * Writes the tracking number into the selected order (via G-Track Desktop).
     * @param notify the answer when the user was asked about the customer email
     *   ([ScanCandidate.mailPrompt]); null = send it automatically where the server would send one.
     */
    fun assign(notify: Boolean? = null) {
        val candidate = _uiState.value.candidate ?: return
        val order = candidate.selected ?: return
        if (candidate.assigning) return
        updateCandidate { it.copy(assigning = true) }
        viewModelScope.launch {
            val number = candidate.parsed.trackingNumber
            val sendMail = notify
                ?: (candidate.mail.enabled && !candidate.askAboutMail && order.mail?.possible != false)
            val result = orderClient.assign(
                settings.current(), order, number, sendMail, candidate.parsed.serviceCode,
            )
            when (result) {
                is OrderResult.Ok -> {
                    // Remember the order with the scan, so History can show it and offer undo.
                    val assignment = Assignment(order.orderNumber, order.addressId, order.displayName)
                    val existing = candidate.existingScanId
                    if (existing != null) {
                        scans.setAssignment(existing, assignment)
                    } else {
                        // New scan: keep it locally (History) and log it on the PC, as before.
                        scans.add(candidate.parsed, candidate.barcodeFormat, assignment)
                        scheduler.enqueue()
                    }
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

    // --- Galaxus parcels: one tracking number, several Galaxus orders --------------------------

    fun setGalaxusMode(on: Boolean) = updateCandidate { it.copy(galaxusMode = on, selected = null) }

    /**
     * Adds a typed order number (only its digits). The whole list is checked again by the server,
     * which also finds a second delivery address.
     * @return false if there is nothing to add (empty or already in the list).
     */
    fun addParcelOrder(text: String): Boolean {
        val number = text.filter(Char::isDigit)
        val candidate = _uiState.value.candidate ?: return false
        if (number.isEmpty()) return false
        if (candidate.parcel.any { it.orderNumber == number }) {
            _uiState.update { it.copy(message = UiText.Res(R.string.parcel_duplicate, number)) }
            return false
        }
        updateCandidate { it.copy(parcel = it.parcel + ParcelEntry(number)) }
        checkParcel()
        return true
    }

    fun removeParcelOrder(orderNumber: String) {
        updateCandidate { c -> c.copy(parcel = c.parcel.filterNot { it.orderNumber == orderNumber }) }
        checkParcel()
    }

    fun checkParcel() {
        val candidate = _uiState.value.candidate ?: return
        val number = candidate.parsed.trackingNumber
        val orders = candidate.parcel.map { it.orderNumber }
        parcelCheck?.cancel()
        // Unchecked until the answer arrives, so "Zuordnen" can't use an outdated check.
        updateCandidate { c -> c.copy(parcel = c.parcel.map { it.copy(check = null) }, parcelError = null) }
        if (orders.isEmpty()) return
        parcelCheck = viewModelScope.launch {
            val result = orderClient.galaxusCheck(settings.current(), number, orders)
            updateCandidate(number) { c ->
                // The list changed meanwhile: that change started its own check.
                if (c.parcel.map { it.orderNumber } != orders) return@updateCandidate c
                when (result) {
                    is OrderResult.Ok -> c.copy(parcel = orders.mapIndexed { i, order ->
                        ParcelEntry(order, result.value.orders.getOrNull(i))
                    })
                    is OrderResult.Error -> c.copy(parcelError = result.message)
                }
            }
        }
    }

    /** Writes the number into every order of the parcel (the server checks everything again). */
    fun assignParcel() {
        val candidate = _uiState.value.candidate ?: return
        if (!candidate.parcelReady || candidate.assigning) return
        updateCandidate { it.copy(assigning = true) }
        viewModelScope.launch {
            val number = candidate.parsed.trackingNumber
            val orders = candidate.parcel.map { it.orderNumber }
            when (val result = orderClient.galaxusAssign(settings.current(), number, orders)) {
                is OrderResult.Ok -> {
                    // One History row per order, so each can be undone on its own.
                    result.value.orders.forEachIndexed { i, order ->
                        val assignment = Assignment(order.orderNumber, order.addressId, "Galaxus ${order.galaxusOrderId}")
                        val existing = candidate.existingScanId
                        if (i == 0 && existing != null) scans.setAssignment(existing, assignment)
                        else scans.add(candidate.parsed, candidate.barcodeFormat, assignment)
                    }
                    scheduler.enqueue()
                    rememberHandled(number)
                    val count = result.value.orders.size
                    val message = if (result.value.dryRun) UiText.Res(R.string.scan_parcel_assigned_test, count)
                    else UiText.Res(R.string.scan_parcel_assigned, number, count)
                    _uiState.update { it.copy(candidate = null, message = message) }
                }
                is OrderResult.Error -> {
                    updateCandidate { it.copy(assigning = false) }
                    _uiState.update { it.copy(message = result.message) }
                    checkParcel()  // show which order is the problem now
                }
            }
        }
    }

    /** Server unreachable or order not in the list: keep the scan and assign it later. */
    fun assignLater() {
        val candidate = _uiState.value.candidate ?: return
        if (candidate.existingScanId != null) {
            // Opened from History: the scan is already stored there, just close the list.
            dismiss()
            return
        }
        viewModelScope.launch {
            submit(candidate, UiText.Res(R.string.scan_saved_for_later, candidate.parsed.trackingNumber))
        }
    }

    /** "Zuordnen" in History: opens the order list for a scan that has no order yet. */
    fun assignExisting(scan: ScanEntity) {
        viewModelScope.launch {
            if (!settings.current().hasOrderScope) {
                _uiState.update { it.copy(message = UiText.Res(R.string.orders_no_user)) }
                return@launch
            }
            val parsed = ParsedTrackingNumber(
                trackingNumber = scan.trackingNumber,
                carrier = Carrier.entries.find { it.name == scan.carrier } ?: Carrier.UNKNOWN,
                rawValue = scan.rawValue,
                // Not stored separately: read again from the stored barcode content.
                serviceCode = TrackingNumberParser.parse(scan.rawValue)?.serviceCode,
            )
            val candidate = ScanCandidate(
                parsed, scan.barcodeFormat, previous = null,
                orders = OrdersState.Loading, existingScanId = scan.id,
                galaxusAvailable = settings.current().galaxusAvailable,
            )
            _uiState.update { it.copy(candidate = candidate, showManualEntry = false) }
            loadOrders(scan.trackingNumber)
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
        val candidate = ScanCandidate(
            parsed, format, scans.latestFor(parsed.trackingNumber), galaxusAvailable = current.galaxusAvailable,
        )
        when {
            // Paired with a personal or location code: always show the list, an order has to be picked.
            current.hasOrderScope -> {
                _uiState.update { it.copy(candidate = candidate.copy(orders = OrdersState.Loading)) }
                loadOrders(parsed.trackingNumber)
            }
            !current.confirmBeforeSending && candidate.previous == null -> submit(candidate)
            else -> _uiState.update { it.copy(candidate = candidate) }
        }
    }

    private suspend fun loadOrders(trackingNumber: String, location: String? = null) {
        val current = settings.current()
        // The open card's DPD service code, so the server can tell DPD Classic from Comfort.
        val serviceCode = _uiState.value.candidate
            ?.takeIf { it.parsed.trackingNumber == trackingNumber }?.parsed?.serviceCode
        val result = orderClient.recentOrders(
            current, location = location, trackingNumber = trackingNumber, serviceCode = serviceCode,
        )
        // G-Track Desktop decides who gets Galaxus parcels; remember it for Settings and the next scan.
        var galaxusAvailable = current.galaxusAvailable
        if (result is OrderResult.Ok && result.value.galaxus != current.galaxusAccess) {
            val updated = current.copy(galaxusAccess = result.value.galaxus)
            settings.save(updated)
            galaxusAvailable = updated.galaxusAvailable
        }
        // The user may have dismissed the card, scanned another number or switched the chips while we waited.
        updateCandidate(trackingNumber) { candidate ->
            if (candidate.scopeLocation?.id != location) return@updateCandidate candidate
            when (result) {
                is OrderResult.Ok -> candidate.copy(
                    orders = OrdersState.Loaded(result.value.orders),
                    availableLocations = result.value.availableLocations.ifEmpty { candidate.availableLocations },
                    mail = result.value.mail,
                    askAboutMail = result.value.mail.enabled && current.mailManualReview,
                    galaxusAvailable = galaxusAvailable,
                    galaxusMode = candidate.galaxusMode && galaxusAvailable,
                )
                is OrderResult.Error -> candidate.copy(orders = OrdersState.Failed(result.message))
            }
        }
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
                    desktopName = pairing.pcName,
                    // A code sets either a user or a location; the other is cleared.
                    userLogin = pairing.user,
                    userName = pairing.userName,
                    locationId = pairing.location,
                    locationName = pairing.locationName,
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
