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
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.AssistChip
import androidx.compose.material3.Card
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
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
import com.softwaare.trackingnumber.orders.MailStatus
import com.softwaare.trackingnumber.scan.Carrier
import com.softwaare.trackingnumber.ui.asString
import com.softwaare.trackingnumber.ui.formatTimestamp

/** @param onAssign "Zuordnen" on a scan without order: opens the order list (scan tab). */
@Composable
fun HistoryScreen(
    modifier: Modifier = Modifier,
    onAssign: (ScanEntity) -> Unit = {},
    viewModel: HistoryViewModel = viewModel(factory = HistoryViewModel.Factory)
) {
    val items by viewModel.items.collectAsStateWithLifecycle()
    val canAssign by viewModel.canAssign.collectAsStateWithLifecycle()
    val undoing by viewModel.undoing.collectAsStateWithLifecycle()
    val message by viewModel.message.collectAsStateWithLifecycle()
    val lost by viewModel.lost.collectAsStateWithLifecycle()
    val mail by viewModel.mail.collectAsStateWithLifecycle()
    val cancellingMail by viewModel.cancellingMail.collectAsStateWithLifecycle()
    val context = LocalContext.current

    // Each time History is opened: are recent assignments still in the ERP?
    LaunchedEffect(Unit) { viewModel.checkAssignments() }

    val snackbarHostState = remember { SnackbarHostState() }
    val messageText = message?.asString()
    LaunchedEffect(messageText) {
        messageText?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.messageShown()
        }
    }

    // Undo changes the ERP, so it asks first.
    var confirmUndo by remember { mutableStateOf<ScanEntity?>(null) }
    confirmUndo?.let { scan ->
        AlertDialog(
            onDismissRequest = { confirmUndo = null },
            title = { Text(stringResource(R.string.history_undo_title)) },
            text = {
                Text(stringResource(R.string.history_undo_message, scan.trackingNumber, scan.assignedOrder.orEmpty()))
            },
            confirmButton = {
                TextButton(onClick = {
                    viewModel.unassign(scan)
                    confirmUndo = null
                }) { Text(stringResource(R.string.history_undo)) }
            },
            dismissButton = {
                TextButton(onClick = { confirmUndo = null }) { Text(stringResource(R.string.scan_cancel)) }
            },
        )
    }

    Box(modifier.fillMaxSize()) {
        if (items.isEmpty()) {
            Text(
                stringResource(R.string.history_no_scans_yet),
                style = MaterialTheme.typography.bodyLarge,
                modifier = Modifier.align(Alignment.Center),
            )
        } else {
            LazyColumn(
                modifier = Modifier.fillMaxSize(),
                contentPadding = PaddingValues(12.dp),
                verticalArrangement = Arrangement.spacedBy(8.dp),
            ) {
                items(items, key = { it.id }) { scan ->
                    ScanRow(
                        scan = scan,
                        canAssign = canAssign,
                        undoing = undoing == scan.id,
                        lostInErp = scan.id in lost,
                        mail = mail[scan.id],
                        cancellingMail = cancellingMail == scan.id,
                        onCancelMail = { viewModel.cancelMail(scan) },
                        onUndo = { confirmUndo = scan },
                        onAssign = { onAssign(scan) },
                        onReassign = { viewModel.reassign(scan) },
                        onForget = { viewModel.forgetAssignment(scan) },
                        onSendAgain = { viewModel.sendAgain(scan) },
                        onShare = { share(context, scan) },
                        onDelete = { viewModel.delete(scan) },
                    )
                }
            }
        }
        SnackbarHost(snackbarHostState, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun ScanRow(
    scan: ScanEntity,
    canAssign: Boolean,
    undoing: Boolean,
    lostInErp: Boolean,
    mail: MailStatus?,
    cancellingMail: Boolean,
    onCancelMail: () -> Unit,
    onUndo: () -> Unit,
    onAssign: () -> Unit,
    onReassign: () -> Unit,
    onForget: () -> Unit,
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
            if (lostInErp) {
                LostAssignmentRow(scan = scan, busy = undoing, onReassign = onReassign, onForget = onForget)
            } else {
                AssignmentRow(scan = scan, canAssign = canAssign, undoing = undoing, onUndo = onUndo, onAssign = onAssign)
                if (scan.assignedOrder != null && mail != null) {
                    MailStatusRow(mail, cancelling = cancellingMail, onCancel = onCancelMail)
                }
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
