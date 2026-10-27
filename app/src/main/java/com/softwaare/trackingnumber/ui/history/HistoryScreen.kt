package com.softwaare.trackingnumber.ui.history

import android.content.Context
import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.data.DeliveryStatus
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.scan.Carrier
import com.softwaare.trackingnumber.ui.formatTimestamp

@Composable
fun HistoryScreen(
    modifier: Modifier = Modifier,
    viewModel: HistoryViewModel = viewModel(factory = HistoryViewModel.Factory)
) {
    val items by viewModel.items.collectAsStateWithLifecycle()
    val context = LocalContext.current

    if (items.isEmpty()) {
        Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text(
                stringResource(R.string.history_no_scans_yet),
                style = MaterialTheme.typography.bodyLarge
            )
        }
        return
    }

    LazyColumn(
        modifier = modifier.fillMaxSize(),
        contentPadding = PaddingValues(12.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        items(items, key = { it.id }) { scan ->
            ScanRow(
                scan = scan,
                onSendAgain = { viewModel.sendAgain(scan) },
                onShare = { share(context, scan) },
                onDelete = { viewModel.delete(scan) },
            )
        }
    }
}

@Composable
private fun ScanRow(
    scan: ScanEntity,
    onSendAgain: () -> Unit,
    onShare: () -> Unit,
    onDelete: () -> Unit
) {
    Card(Modifier.fillMaxWidth()) {
        Column(Modifier.padding(start = 16.dp, end = 8.dp, top = 12.dp, bottom = 4.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    scan.trackingNumber,
                    modifier = Modifier.weight(1f),
                    fontFamily = FontFamily.Monospace,
                    fontWeight = FontWeight.Bold,
                )
                AssistChip(onClick = {}, label = { Text(statusLabel(scan)) })
            }
            val carrier = Carrier.entries.find { it.name == scan.carrier} ?: Carrier.UNKNOWN
            val carrierLabel = stringResource(carrier.displayName)
            val date = formatTimestamp(scan.scannedAt)
            Text(
                stringResource(R.string.history_carrier_and_timestamp, carrierLabel, date),
                style = MaterialTheme.typography.bodySmall,
            )
            if (scan.status != DeliveryStatus.DELIVERED && scan.lastError != null) {
                Text(
                    scan.lastError,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.error
                )
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButton(onClick = onShare) { Text(stringResource(R.string.history_share)) }
                TextButton(onClick = onSendAgain) { Text(stringResource(R.string.history_send_again)) }
                TextButton(onClick = onDelete) { Text(stringResource(R.string.history_delete)) }
            }
        }
    }
}

@Composable
private fun statusLabel(scan: ScanEntity): String = when (scan.status) {
    DeliveryStatus.PENDING -> if (scan.attempts > 0) stringResource(
        R.string.history_retrying,
        scan.attempts
    ) else stringResource(R.string.history_pending)

    DeliveryStatus.DELIVERED -> stringResource(R.string.history_sent_via, scan.deliveredVia ?: "?")
    DeliveryStatus.FAILED -> stringResource(R.string.history_failed)
}

/** Manual fallback: hand the number to any app (mail client, messenger, …). */
private fun share(context: Context, scan: ScanEntity) {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, "[TRACKING] ${scan.trackingNumber}")
        putExtra(Intent.EXTRA_TEXT, scan.trackingNumber)
    }
    context.startActivity(Intent.createChooser(intent,
        context.getString(R.string.history_share_tracking_number)))
}
