package com.softwaare.trackingnumber

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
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
import com.softwaare.trackingnumber.ui.scan.ScanScreen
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
        setContent {
            TrackingTheme {
                var tab by rememberSaveable { mutableStateOf(Tab.SCAN) }
                Scaffold(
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
                    when (tab) {
                        // The camera is only bound while the scan tab is shown.
                        Tab.SCAN -> ScanScreen(content)
                        Tab.HISTORY -> HistoryScreen(content)
                        Tab.SETTINGS -> SettingsScreen(content)
                    }
                }
            }
        }
    }
}
