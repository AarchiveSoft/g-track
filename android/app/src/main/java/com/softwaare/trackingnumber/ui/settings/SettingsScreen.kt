package com.softwaare.trackingnumber.ui.settings

import androidx.compose.foundation.clickable
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.softwaare.trackingnumber.BuildConfig
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.ui.asString

@Composable
fun SettingsScreen(
    modifier: Modifier = Modifier,
    viewModel: SettingsViewModel = viewModel(factory = SettingsViewModel.Factory)
) {
    val saved by viewModel.saved.collectAsStateWithLifecycle()
    val status by viewModel.status.collectAsStateWithLifecycle()
    val busy by viewModel.busy.collectAsStateWithLifecycle()

    val settings = saved ?: run {
        Box(
            modifier.fillMaxSize(),
            contentAlignment = Alignment.Center
        ) { CircularProgressIndicator() }
        return
    }

    val snackbarHostState = remember { SnackbarHostState() }
    val statusText = status?.asString()
    LaunchedEffect(statusText) {
        statusText?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.statusShown()
        }
    }

    Box(modifier.fillMaxSize()) {
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            // Connection: read-only; changed only by scanning a pairing QR code in the scan tab.
            Section(stringResource(R.string.settings_connection))
            ConnectionCard(settings = settings, testing = busy, onTest = viewModel::testConnection)

            // Kiosk phones: Android's Wi-Fi settings are out of reach, so the location joins here.
            if (viewModel.isKioskPhone) {
                Section(stringResource(R.string.wifi_section))
                WifiSection()
            }

            Section(stringResource(R.string.settings_general))
            // Local text state while typing; the ViewModel saves it shortly after typing stops.
            var deviceName by rememberSaveable { mutableStateOf(settings.deviceName) }
            OutlinedTextField(
                value = deviceName,
                onValueChange = {
                    deviceName = it
                    viewModel.updateDeviceName(it)
                },
                label = { Text(stringResource(R.string.settings_device_name_blank_phone_model)) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth(),
            )

            Section(stringResource(R.string.settings_mail))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.settings_mail_manual_review),
                    style = MaterialTheme.typography.bodyLarge,
                    modifier = Modifier.weight(1f),
                )
                Switch(
                    checked = settings.mailManualReview,
                    onCheckedChange = viewModel::setMailManualReview,
                )
            }
            Text(
                stringResource(R.string.settings_mail_manual_review_explainer),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )

            // Only for people G-Track Desktop gave Galaxus access (known after the first order list).
            if (settings.galaxusAccess.isNotBlank()) {
                Section(stringResource(R.string.settings_galaxus))
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        stringResource(R.string.settings_galaxus_parcels),
                        style = MaterialTheme.typography.bodyLarge,
                        modifier = Modifier.weight(1f),
                    )
                    Switch(
                        checked = settings.galaxusAvailable,
                        onCheckedChange = viewModel::setGalaxusEnabled,
                        // "always": set in G-Track Desktop, not switchable here.
                        enabled = settings.galaxusAccess == "optional",
                    )
                }
                Text(
                    stringResource(
                        if (settings.galaxusAccess == "always") R.string.settings_galaxus_always
                        else R.string.settings_galaxus_optional
                    ),
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }

            // Kiosk phone in maintenance: the admin functions.
            if (viewModel.isKioskPhone && !settings.kioskEnabled) {
                Section(stringResource(R.string.kiosk_section))
                KioskSection(
                    pinSet = settings.kioskPinHash.isNotBlank(),
                    onLock = viewModel::lockKiosk,
                    onSetPin = viewModel::setKioskPin,
                    onRemove = viewModel::removeKiosk,
                )
            }

            // Hidden admin exit on kiosk phones: tap the version 7 times.
            var versionTaps by remember { mutableIntStateOf(0) }
            var askPin by remember { mutableStateOf(false) }
            Text(
                stringResource(R.string.settings_version, BuildConfig.VERSION_NAME),
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                textAlign = TextAlign.Center,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 24.dp)
                    .clickable(
                        interactionSource = remember { MutableInteractionSource() },
                        indication = null,
                    ) {
                        if (viewModel.isKioskPhone && settings.kioskEnabled && ++versionTaps >= UNLOCK_TAPS) {
                            versionTaps = 0
                            askPin = true
                        }
                    },
            )
            if (askPin) {
                UnlockKioskDialog(onDismiss = { askPin = false }, onPin = viewModel::unlockKiosk)
            }
        }
        SnackbarHost(snackbarHostState, Modifier.align(Alignment.BottomCenter))
    }
}

private const val UNLOCK_TAPS = 7

@Composable
private fun Section(title: String) {
    Text(
        title,
        style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.padding(top = 12.dp)
    )
}
