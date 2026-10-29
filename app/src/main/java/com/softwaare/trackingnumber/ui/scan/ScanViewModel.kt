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

data class ScanCandidate(
    val parsed: ParsedTrackingNumber,
    val barcodeFormat: String,
    /** Most recent earlier scan of the same number, if any (duplicate warning). */
    val previous: ScanEntity?,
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

        val candidate = ScanCandidate(parsed, format, scans.latestFor(parsed.trackingNumber))
        if (!settings.current().confirmBeforeSending && candidate.previous == null) {
            submit(candidate)
        } else {
            _uiState.update { it.copy(candidate = candidate) }
        }
    }

    private suspend fun submit(candidate: ScanCandidate) {
        scans.add(candidate.parsed, candidate.barcodeFormat)
        scheduler.enqueue()
        rememberHandled(candidate.parsed.trackingNumber)
        _uiState.update {
            it.copy(candidate = null, message = UiText.Res(R.string.scan_queued, candidate.parsed.trackingNumber))
        }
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
                ScanViewModel(container.scanRepository, container.settingsRepository, container.deliveryScheduler)
            }
        }
    }
}
