package com.softwaare.trackingnumber

import android.os.Bundle
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.ui.Alignment
import androidx.compose.ui.unit.dp
import androidx.lifecycle.Lifecycle
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.lifecycleScope
import androidx.lifecycle.repeatOnLifecycle
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.map
import kotlinx.coroutines.launch
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.SystemBarStyle
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import com.softwaare.trackingnumber.ui.settings.WifiDialog
import androidx.compose.foundation.layout.WindowInsets
import androidx.compose.foundation.layout.statusBars
import androidx.compose.foundation.layout.windowInsetsTopHeight
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.ui.graphics.Color
import androidx.annotation.StringRes
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.History
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.res.stringResource
import com.softwaare.trackingnumber.ui.history.HistoryScreen
import androidx.lifecycle.viewmodel.compose.viewModel
import com.softwaare.trackingnumber.ui.scan.ScanScreen
import com.softwaare.trackingnumber.ui.scan.ScanViewModel
import com.softwaare.trackingnumber.ui.settings.SettingsScreen
import com.softwaare.trackingnumber.ui.theme.TrackingTheme

private enum class Tab(@param:StringRes val label: Int, val icon: ImageVector) {
    SCAN(R.string.tab_scan, Icons.Filled.QrCodeScanner),
    HISTORY(R.string.tab_history, Icons.Filled.History),
    SETTINGS(R.string.tab_settings, Icons.Filled.Settings),
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        val container = (application as TrackingApp).container
        val kiosk = container.kiosk
        val settingsRepository = container.settingsRepository
        // Kiosk phones: lock (or, in maintenance, unlock) every time G-Track comes to the front.
        lifecycleScope.launch {
            repeatOnLifecycle(Lifecycle.State.RESUMED) {
                settingsRepository.settings.map { it.kioskEnabled }.distinctUntilChanged().collect { on ->
                    if (on) kiosk.enter(this@MainActivity) else kiosk.leave(this@MainActivity)
                }
            }
        }
        setContent {
            TrackingTheme {
                var tab by rememberSaveable { mutableStateOf(Tab.SCAN) }
                val settings by settingsRepository.settings.collectAsStateWithLifecycle(initialValue = null)
                val kioskPhone = remember { kiosk.isDeviceOwner }
                val locked = kioskPhone && settings?.kioskEnabled == true
                val scope = rememberCoroutineScope()
                val kioskWifi = remember { container.kioskWifi }
                val onWifi by kioskWifi.onWifi.collectAsStateWithLifecycle(initialValue = kioskWifi.isOnWifi())
                var wifiDialog by rememberSaveable { mutableStateOf(false) }
                if (wifiDialog) WifiDialog(onDismiss = { wifiDialog = false })
                // Locked, the system draws the bar icons white whatever the app asks for (seen on
                // Motorola), so they vanish on a light theme. Black bars keep them readable.
                LaunchedEffect(locked) {
                    if (locked) {
                        enableEdgeToEdge(
                            statusBarStyle = SystemBarStyle.dark(android.graphics.Color.TRANSPARENT),
                            navigationBarStyle = SystemBarStyle.dark(android.graphics.Color.BLACK),
                        )
                    } else {
                        enableEdgeToEdge()
                    }
                }
                // Locked: Back never leaves G-Track; it returns to the scan tab (screens inside
                // the scan tab handle Back themselves first).
                BackHandler(enabled = locked && tab != Tab.SCAN) { tab = Tab.SCAN }
                BackHandler(enabled = locked && tab == Tab.SCAN) {}
                Scaffold(
                    topBar = {
                        val s = settings
                        if (locked) {
                            Column {
                                Box(Modifier.fillMaxWidth().windowInsetsTopHeight(WindowInsets.statusBars).background(Color.Black))
                                if (!onWifi) NoWifiBanner(onSetUp = { wifiDialog = true })
                            }
                        }
                        if (kioskPhone && s != null && !s.kioskEnabled) {
                            MaintenanceBanner(
                                canLock = s.kioskPinHash.isNotBlank(),
                                onLock = {
                                    scope.launch { settingsRepository.save(settingsRepository.current().copy(kioskEnabled = true)) }
                                },
                                onSetUp = { tab = Tab.SETTINGS },
                            )
                        }
                    },
                    bottomBar = {
                        NavigationBar {
                            Tab.entries.forEach {
                                NavigationBarItem(
                                    selected = tab == it,
                                    onClick = { tab = it },
                                    icon = { Icon(it.icon, contentDescription = null) },
                                    label = { Text(stringResource(it.label)) },
                                )
                            }
                        }
                    },
                ) { padding ->
                    val content = Modifier.padding(padding)
                    // Same instance the scan tab uses (both are scoped to this activity).
                    val scanViewModel: ScanViewModel = viewModel(factory = ScanViewModel.Factory)
                    when (tab) {
                        // The camera is only bound while the scan tab is shown.
                        Tab.SCAN -> ScanScreen(content, scanViewModel)
                        Tab.HISTORY -> HistoryScreen(
                            content,
                            // "Zuordnen" on a saved scan: open the order list in the scan tab.
                            onAssign = { scan ->
                                scanViewModel.assignExisting(scan)
                                tab = Tab.SCAN
                            },
                        )
                        Tab.SETTINGS -> SettingsScreen(content)
                    }
                }
            }
        }
    }
}

/** Kiosk phone in maintenance: easy to see, so it isn't handed back unlocked by mistake. */
@Composable
private fun MaintenanceBanner(canLock: Boolean, onLock: () -> Unit, onSetUp: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.errorContainer)
            .statusBarsPadding()
            .padding(start = 16.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            stringResource(if (canLock) R.string.kiosk_banner_maintenance else R.string.kiosk_banner_setup),
            color = MaterialTheme.colorScheme.onErrorContainer,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
        )
        TextButton(onClick = if (canLock) onLock else onSetUp) {
            Text(stringResource(if (canLock) R.string.kiosk_lock else R.string.kiosk_set_up))
        }
    }
}

/** Kiosk phone without Wi-Fi: nothing reaches G-Track Desktop, and staff can't open Android's settings. */
@Composable
private fun NoWifiBanner(onSetUp: () -> Unit) {
    Row(
        Modifier
            .fillMaxWidth()
            .background(MaterialTheme.colorScheme.errorContainer)
            .padding(start = 16.dp, end = 8.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Text(
            stringResource(R.string.wifi_banner),
            color = MaterialTheme.colorScheme.onErrorContainer,
            style = MaterialTheme.typography.bodyMedium,
            modifier = Modifier.weight(1f),
        )
        TextButton(onClick = onSetUp) { Text(stringResource(R.string.wifi_set_up)) }
    }
}
