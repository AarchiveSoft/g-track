package com.softwaare.trackingnumber.ui.scan

import android.Manifest
import android.content.pm.PackageManager
import android.util.Size
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.core.ImageAnalysis
import androidx.camera.view.CameraController
import androidx.camera.view.LifecycleCameraController
import androidx.camera.view.PreviewView
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.FlashlightOff
import androidx.compose.material.icons.filled.FlashlightOn
import androidx.compose.material.icons.filled.Keyboard
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.LifecycleEventEffect
import androidx.lifecycle.compose.LocalLifecycleOwner
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.google.mlkit.vision.barcode.common.Barcode
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.scan.BarcodeAnalyzer
import com.softwaare.trackingnumber.scan.Carrier
import com.softwaare.trackingnumber.ui.asString
import com.softwaare.trackingnumber.ui.formatTimestamp
import java.util.concurrent.Executors
import kotlinx.coroutines.delay

@Composable
fun ScanScreen(
    modifier: Modifier = Modifier,
    viewModel: ScanViewModel = viewModel(factory = ScanViewModel.Factory)
) {
    val context = LocalContext.current
    val state by viewModel.uiState.collectAsStateWithLifecycle()

    var hasCameraPermission by remember {
        mutableStateOf(
            ContextCompat.checkSelfPermission(
                context,
                Manifest.permission.CAMERA
            ) == PackageManager.PERMISSION_GRANTED
        )
    }
    val permissionLauncher =
        rememberLauncherForActivityResult(ActivityResultContracts.RequestPermission()) {
            hasCameraPermission = it
        }
    LaunchedEffect(Unit) {
        if (!hasCameraPermission) permissionLauncher.launch(Manifest.permission.CAMERA)
    }

    val snackbarHostState = remember { SnackbarHostState() }
    val messageText = state.message?.asString()
    LaunchedEffect(messageText) {
        messageText?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.messageShown()
        }
    }

    val scanSound = rememberScanSound()
    // Beep once per new scan: keyed on the number, not the whole card (which changes on every tap),
    // and not when the list was opened from History.
    val beepFor = state.candidate?.takeIf { it.existingScanId == null }?.parsed?.trackingNumber
    LaunchedEffect(beepFor) {
        if (beepFor != null) scanSound.play()
    }

    // The camera pauses after CAMERA_IDLE_MS without a scan: running all day on the stand makes the phone
    // hot. Any barcode seen, a new card, or coming back to the app counts as activity.
    var cameraActive by remember { mutableStateOf(true) }
    val lastActivity = remember { longArrayOf(System.currentTimeMillis()) }
    fun touch() { lastActivity[0] = System.currentTimeMillis() }
    LifecycleEventEffect(Lifecycle.Event.ON_RESUME) { touch(); cameraActive = true }
    LaunchedEffect(state.candidate, state.showManualEntry) { touch() }
    LaunchedEffect(cameraActive) {
        while (cameraActive) {
            delay(10_000)
            if (System.currentTimeMillis() - lastActivity[0] > CAMERA_IDLE_MS) cameraActive = false
        }
    }

    // Paired with a personal code: pick the order full screen. The camera is released meanwhile.
    state.candidate?.takeIf { it.orders != OrdersState.NotPaired }?.let { candidate ->
        AssignScreen(
            candidate = candidate,
            snackbarHostState = snackbarHostState,
            onSelect = viewModel::selectOrder,
            onScopeChange = viewModel::selectScope,
            onRetry = viewModel::retryOrders,
            onAssign = viewModel::assign,
            onAssignLater = viewModel::assignLater,
            onClose = viewModel::dismiss,
            modifier = modifier,
            onGalaxusMode = viewModel::setGalaxusMode,
            onParcelAdd = viewModel::addParcelOrder,
            onParcelRemove = viewModel::removeParcelOrder,
            onParcelRetry = viewModel::checkParcel,
            onParcelAssign = viewModel::assignParcel,
        )
        return
    }

    Box(
        modifier
            .fillMaxSize()
            .background(Color.Black)
    ) {
        if (hasCameraPermission && cameraActive) {
            BarcodeCameraPreview(
                onBarcodes = { touch(); viewModel.onBarcodesDetected(it) },
                torchOn = state.torchOn,
            )
            AimingFrame(Modifier.align(Alignment.Center))
        } else if (hasCameraPermission) {
            Column(
                Modifier
                    .fillMaxSize()
                    .clickable { touch(); cameraActive = true },
                verticalArrangement = Arrangement.Center,
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Icon(Icons.Filled.QrCodeScanner, contentDescription = null, tint = Color.White,
                    modifier = Modifier.size(72.dp))
                Spacer(Modifier.height(12.dp))
                Text(stringResource(R.string.scan_camera_paused), color = Color.White,
                    style = MaterialTheme.typography.titleMedium, textAlign = TextAlign.Center)
            }
        } else {
            Column(
                Modifier
                    .align(Alignment.Center)
                    .padding(24.dp),
                horizontalAlignment = Alignment.CenterHorizontally,
            ) {
                Text(stringResource(R.string.scan_camera_needed_prompt), color = Color.White)
                Spacer(Modifier.height(12.dp))
                Button(onClick = { permissionLauncher.launch(Manifest.permission.CAMERA) }) {
                    Text(stringResource(R.string.scan_camera_permission_grant))
                }
            }
        }

        Column(
            Modifier
                .align(Alignment.BottomCenter)
                .fillMaxWidth()
                .padding(16.dp)
        ) {
            SnackbarHost(snackbarHostState)
            val candidate = state.candidate
            if (candidate != null) {
                CandidateCard(candidate, onConfirm = viewModel::confirm, onDismiss = viewModel::dismiss)
            } else {
                Row(
                    Modifier.fillMaxWidth(),
                    horizontalArrangement = Arrangement.SpaceBetween,
                    verticalAlignment = Alignment.CenterVertically,
                ) {
                    FilledTonalIconButton(onClick = viewModel::toggleTorch) {
                        Icon(
                            if (state.torchOn) Icons.Filled.FlashlightOff else Icons.Filled.FlashlightOn,
                            contentDescription = stringResource(R.string.scan_toggle_flashlight),
                        )
                    }
                    Text(
                        stringResource(R.string.scan_camera_instruction),
                        color = Color.White,
                        textAlign = TextAlign.Center,
                        modifier = Modifier
                            .weight(1f)
                            .padding(horizontal = 8.dp),
                    )
                    FilledTonalIconButton(onClick = { viewModel.setManualEntryVisible(true) }) {
                        Icon(
                            Icons.Filled.Keyboard,
                            contentDescription = stringResource(R.string.scan_enter_number_manually)
                        )
                    }
                }
            }
        }
    }

    if (state.showManualEntry) {
        ManualEntryDialog(
            onSubmit = viewModel::submitManual,
            onDismiss = { viewModel.setManualEntryVisible(false) },
        )
    }
    state.pairing?.let { info ->
        AlertDialog(
            onDismissRequest = viewModel::dismissPairing,
            title = { Text(stringResource(R.string.pairing_title)) },
            text = {
                val address = "${info.host}:${info.port}"
                Text(
                    when {
                        info.location.isNotBlank() ->
                            stringResource(R.string.pairing_message_location, info.pcName, address, info.locationName)
                        info.userName.isNotBlank() ->
                            stringResource(R.string.pairing_message_user, info.pcName, address, info.userName)
                        else -> stringResource(R.string.pairing_message, info.pcName, address)
                    }
                )
            },
            confirmButton = {
                TextButton(onClick = viewModel::confirmPairing) { Text(stringResource(R.string.pairing_connect)) }
            },
            dismissButton = {
                TextButton(onClick = viewModel::dismissPairing) { Text(stringResource(R.string.scan_cancel)) }
            },
        )
    }
}

@Composable
private fun BarcodeCameraPreview(onBarcodes: (List<Barcode>) -> Unit, torchOn: Boolean) {
    val currentOnBarcodes by rememberUpdatedState(onBarcodes)
    val analyzer = remember { BarcodeAnalyzer { currentOnBarcodes(it) } }
    CameraPreview(analyzer, torchOn, onRelease = analyzer::close)
}

/** Full-size camera picture whose frames go to [analyzer]; [onRelease] when it is closed. */
@Composable
internal fun CameraPreview(analyzer: ImageAnalysis.Analyzer, torchOn: Boolean, onRelease: () -> Unit) {
    val context = LocalContext.current
    val lifecycleOwner = LocalLifecycleOwner.current
    val executor = remember { Executors.newSingleThreadExecutor() }
    val controller = remember {
        LifecycleCameraController(context).apply {
            setEnabledUseCases(CameraController.IMAGE_ANALYSIS)
            // The default 640x480 frames are too coarse for long, dense barcodes like the DPD label one.
            imageAnalysisResolutionSelector = ResolutionSelector.Builder()
                .setResolutionStrategy(
                    ResolutionStrategy(Size(1920, 1080), ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER)
                )
                .build()
            setImageAnalysisAnalyzer(executor, analyzer)
        }
    }

    DisposableEffect(lifecycleOwner) {
        controller.bindToLifecycle(lifecycleOwner)
        onDispose { controller.unbind() }
    }
    DisposableEffect(Unit) {
        onDispose {
            controller.clearImageAnalysisAnalyzer()
            onRelease()
            executor.shutdown()
        }
    }
    LaunchedEffect(torchOn) { controller.enableTorch(torchOn) }

    AndroidView(
        modifier = Modifier.fillMaxSize(),
        factory = { ctx ->
            PreviewView(ctx).apply {
                scaleType = PreviewView.ScaleType.FILL_CENTER
                this.controller = controller
            }
        },
    )
}

@Composable
private fun AimingFrame(modifier: Modifier) {
    Box(
        modifier
            .fillMaxWidth(0.85f)
            .height(160.dp)
            .border(2.dp, Color.White.copy(alpha = 0.8f), RoundedCornerShape(12.dp))
    )
}

/** Number, carrier guess and duplicate warning; shared by the card and the assign screen. */
@Composable
internal fun ScanDetails(candidate: ScanCandidate) {
    Column {
        Text(
            stringResource(R.string.scan_tracking_number_detected),
            style = MaterialTheme.typography.labelLarge
        )
        Spacer(Modifier.height(4.dp))
        Text(
            candidate.parsed.trackingNumber,
            style = MaterialTheme.typography.headlineSmall,
            fontFamily = FontFamily.Monospace,
            fontWeight = FontWeight.Bold,
        )
        val carrier = candidate.parsed.carrier
        val dispName = stringResource(carrier.displayName)
        val carrierFormat = candidate.barcodeFormat

        Text(
            if (carrier == Carrier.UNKNOWN) stringResource(
                R.string.scan_carrier_unknown,
                carrierFormat
            )
            else stringResource(
                R.string.scan_probably_carriername_and_format,
                dispName,
                carrierFormat
            ),
            style = MaterialTheme.typography.bodySmall,
        )
        candidate.previous?.let {
            Spacer(Modifier.height(8.dp))
            Text(
                stringResource(
                    R.string.scan_already_scanned_on_timestamp,
                    formatTimestamp(it.scannedAt),
                    it.status.name.lowercase()
                ),
                color = MaterialTheme.colorScheme.error,
                style = MaterialTheme.typography.bodyMedium,
            )
        }
    }
}

/** Without a personal user: the original "Senden" card over the camera. */
@Composable
private fun CandidateCard(candidate: ScanCandidate, onConfirm: () -> Unit, onDismiss: () -> Unit) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp)) {
            ScanDetails(candidate)
            Spacer(Modifier.height(12.dp))
            Row(
                Modifier.fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.End)
            ) {
                OutlinedButton(onClick = onDismiss) { Text(stringResource(R.string.scan_rescan)) }
                Button(onClick = onConfirm) {
                    Text(
                        if (candidate.previous != null) stringResource(R.string.scan_send_anyway) else stringResource(
                            R.string.scan_send
                        )
                    )
                }
            }
        }
    }
}

@Composable
private fun ManualEntryDialog(onSubmit: (String) -> Boolean, onDismiss: () -> Unit) {
    var text by remember { mutableStateOf("") }
    var invalid by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.scan_enter_tracking_number_prompt)) },
        text = {
            OutlinedTextField(
                value = text,
                onValueChange = { text = it; invalid = false },
                singleLine = true,
                isError = invalid,
                supportingText = if (invalid) {
                    { Text(stringResource(R.string.scan_8_40_letters_digits_expected_hint)) }
                } else null,
            )
        },
        confirmButton = {
            TextButton(onClick = { invalid = !onSubmit(text) }) {
                Text(
                    stringResource(
                        R.string.scan_ok
                    )
                )
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.scan_cancel)) } },
    )
}

/** Camera pauses after this long without a scan (tap to resume). */
private const val CAMERA_IDLE_MS = 2 * 60_000L
