package com.softwaare.trackingnumber.ui.settings

import androidx.annotation.StringRes
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Visibility
import androidx.compose.material.icons.filled.VisibilityOff
import androidx.compose.material.icons.filled.Wifi
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.kiosk.KioskWifi
import kotlinx.coroutines.launch

@Composable
fun rememberKioskWifi(): KioskWifi {
    val context = LocalContext.current
    return remember { (context.applicationContext as TrackingApp).container.kioskWifi }
}

/** Settings section on kiosk phones: the current Wi-Fi and a button to choose another. */
@Composable
fun WifiSection() {
    val wifi = rememberKioskWifi()
    val onWifi by wifi.onWifi.collectAsStateWithLifecycle(initialValue = wifi.isOnWifi())
    var open by remember { mutableStateOf(false) }
    // Re-read the name whenever the connection changes or the dialog closes.
    val ssid = remember(onWifi, open) { wifi.currentSsid() }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(
            when {
                ssid != null -> stringResource(R.string.wifi_current, ssid)
                onWifi -> stringResource(R.string.wifi_connected)
                else -> stringResource(R.string.wifi_none)
            },
            style = MaterialTheme.typography.bodyLarge,
            color = if (onWifi) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.error,
            modifier = Modifier.weight(1f),
        )
        OutlinedButton(onClick = { open = true }) { Text(stringResource(R.string.wifi_choose)) }
    }
    if (open) WifiDialog(onDismiss = { open = false })
}

/** Choose a network in range (or type one), enter the password, connect. */
@Composable
fun WifiDialog(onDismiss: () -> Unit) {
    val wifi = rememberKioskWifi()
    val scope = rememberCoroutineScope()
    var scanRound by remember { mutableIntStateOf(0) }
    var networks by remember { mutableStateOf<List<KioskWifi.Network>?>(null) }
    var selected by remember { mutableStateOf<KioskWifi.Network?>(null) }
    var manual by remember { mutableStateOf(false) }
    var name by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var showPassword by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    @StringRes var message by remember { mutableStateOf<Int?>(null) }

    LaunchedEffect(scanRound) {
        networks = null
        networks = wifi.scan()
    }

    val choosing = selected == null && !manual
    val security = selected?.security ?: KioskWifi.Security.PSK
    val ssid = selected?.ssid ?: name.trim()
    val canConnect = !busy && ssid.isNotEmpty() && (security == KioskWifi.Security.OPEN || password.length >= 8)
    val back = {
        selected = null
        manual = false
        password = ""
        message = null
    }

    AlertDialog(
        onDismissRequest = { if (!busy) onDismiss() },
        title = { Text(stringResource(R.string.wifi_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                if (choosing) {
                    val list = networks
                    when {
                        list == null -> Row(verticalAlignment = Alignment.CenterVertically) {
                            CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                            Text(stringResource(R.string.wifi_searching), Modifier.padding(start = 12.dp))
                        }
                        list.isEmpty() -> Text(stringResource(R.string.wifi_none_found))
                        else -> LazyColumn(Modifier.heightIn(max = 320.dp)) {
                            items(list, key = { it.ssid }) { network ->
                                NetworkRow(network) {
                                    if (network.security == KioskWifi.Security.UNSUPPORTED) {
                                        message = R.string.wifi_unsupported
                                    } else {
                                        selected = network
                                        message = null
                                    }
                                }
                            }
                        }
                    }
                    TextButton(onClick = { manual = true; message = null }) { Text(stringResource(R.string.wifi_other)) }
                } else {
                    if (manual) {
                        OutlinedTextField(
                            value = name, onValueChange = { name = it }, singleLine = true,
                            label = { Text(stringResource(R.string.wifi_name)) }, modifier = Modifier.fillMaxWidth(),
                        )
                    } else {
                        Text(ssid, style = MaterialTheme.typography.titleMedium)
                    }
                    if (security != KioskWifi.Security.OPEN) {
                        OutlinedTextField(
                            value = password, onValueChange = { password = it }, singleLine = true,
                            label = { Text(stringResource(R.string.wifi_password)) },
                            visualTransformation = if (showPassword) VisualTransformation.None else PasswordVisualTransformation(),
                            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password),
                            trailingIcon = {
                                IconButton(onClick = { showPassword = !showPassword }) {
                                    Icon(if (showPassword) Icons.Filled.VisibilityOff else Icons.Filled.Visibility, null)
                                }
                            },
                            modifier = Modifier.fillMaxWidth(),
                        )
                    }
                }
                message?.let { Text(stringResource(it), color = MaterialTheme.colorScheme.error) }
            }
        },
        confirmButton = {
            if (choosing) {
                TextButton(onClick = { scanRound++ }, enabled = networks != null) { Text(stringResource(R.string.wifi_rescan)) }
            } else {
                TextButton(
                    enabled = canConnect,
                    onClick = {
                        busy = true
                        message = null
                        scope.launch {
                            val ok = wifi.connect(ssid, security, password)
                            busy = false
                            if (ok) onDismiss() else message = R.string.wifi_failed
                        }
                    },
                ) {
                    if (busy) CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    else Text(stringResource(R.string.wifi_connect))
                }
            }
        },
        dismissButton = {
            TextButton(enabled = !busy, onClick = { if (choosing) onDismiss() else back() }) {
                Text(stringResource(if (choosing) R.string.wifi_close else R.string.wifi_back))
            }
        },
    )
}

@Composable
private fun NetworkRow(network: KioskWifi.Network, onClick: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .clickable(onClick = onClick)
            .padding(vertical = 10.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(
            Icons.Filled.Wifi, contentDescription = null,
            tint = MaterialTheme.colorScheme.primary.copy(alpha = 0.4f + 0.2f * network.level),
        )
        Text(network.ssid, style = MaterialTheme.typography.bodyLarge, modifier = Modifier
            .weight(1f)
            .padding(start = 12.dp))
        if (network.security != KioskWifi.Security.OPEN) {
            Icon(Icons.Filled.Lock, contentDescription = null, Modifier.size(18.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}
