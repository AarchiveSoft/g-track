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
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.softwaare.trackingnumber.data.DeliveryStatus
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.ui.formatTimestamp

@Composable
fun HistoryScreen(modifier: Modifier = Modifier, viewModel: HistoryViewModel = viewModel(factory = HistoryViewModel.Factory)) {
    val items by viewModel.items.collectAsStateWithLifecycle()
    val context = LocalContext.current

    if (items.isEmpty()) {
        Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Text("No scans yet", style = MaterialTheme.typography.bodyLarge)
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
private fun ScanRow(scan: ScanEntity, onSendAgain: () -> Unit, onShare: () -> Unit, onDelete: () -> Unit) {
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
            Text(
                "${scan.carrier.lowercase().replaceFirstChar(Char::titlecase)} · ${formatTimestamp(scan.scannedAt)}",
                style = MaterialTheme.typography.bodySmall,
            )
            if (scan.status != DeliveryStatus.DELIVERED && scan.lastError != null) {
                Text(scan.lastError, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.error)
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.End) {
                TextButton(onClick = onShare) { Text("Share") }
                TextButton(onClick = onSendAgain) { Text("Send again") }
                TextButton(onClick = onDelete) { Text("Delete") }
            }
        }
    }
}

private fun statusLabel(scan: ScanEntity): String = when (scan.status) {
    DeliveryStatus.PENDING -> if (scan.attempts > 0) "Retrying (${scan.attempts})" else "Pending"
    DeliveryStatus.DELIVERED -> "Sent via ${scan.deliveredVia}"
    DeliveryStatus.FAILED -> "Failed"
}

/** Manual fallback: hand the number to any app (mail client, messenger, …). */
private fun share(context: Context, scan: ScanEntity) {
    val intent = Intent(Intent.ACTION_SEND).apply {
        type = "text/plain"
        putExtra(Intent.EXTRA_SUBJECT, "[TRACKING] ${scan.trackingNumber}")
        putExtra(Intent.EXTRA_TEXT, scan.trackingNumber)
    }
    context.startActivity(Intent.createChooser(intent, "Share tracking number"))
}
