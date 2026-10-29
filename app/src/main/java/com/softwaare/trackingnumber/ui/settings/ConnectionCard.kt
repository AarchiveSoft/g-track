package com.softwaare.trackingnumber.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.LinkOff
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.settings.AppSettings


@Composable
fun ConnectionCard(settings: AppSettings, testing: Boolean, onTest: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val connected = settings.isPaired

    OutlinedCard(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Icon(
                    if (connected) Icons.Filled.CheckCircle else Icons.Filled.LinkOff,
                    contentDescription = null,
                    tint = if (connected) colors.primary else colors.error,
                )
                Spacer(Modifier.width(8.dp))
                Text(
                    if (connected) {
                        stringResource(
                            R.string.settings_connected_to,
                            settings.desktopName.ifBlank { settings.desktopHost })
                    } else {
                        stringResource(R.string.settings_not_connected)
                    },
                    style = MaterialTheme.typography.titleMedium,
                )
            }
            if (connected) {
                Text(
                    "${settings.desktopHost}:${settings.desktopPort}",
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.onSurfaceVariant,
                )
                Text(
                    when {
                        settings.locationId.isNotBlank() -> stringResource(
                            R.string.settings_shared_device,
                            settings.locationName
                        )

                        settings.userName.isNotBlank() -> stringResource(
                            R.string.settings_signed_in_as,
                            settings.userName
                        )

                        else -> stringResource(R.string.settings_no_user)
                    },
                    style = MaterialTheme.typography.bodyMedium,
                    color = if (settings.hasOrderScope) colors.onSurfaceVariant else colors.error,
                )
                Spacer(Modifier.height(8.dp))
                OutlinedButton(onClick = onTest, enabled = !testing) {
                    Text(stringResource(R.string.settings_test_connection))
                }
            }
        }
    }
    Text(
        stringResource(R.string.settings_pair_hint),
        style = MaterialTheme.typography.bodySmall,
        color = colors.onSurfaceVariant,
    )
}
