package com.softwaare.trackingnumber.ui.scan

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.KeyboardActions
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.DocumentScanner
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.ui.asString
import com.softwaare.trackingnumber.ui.formatIsoDate

/**
 * Galaxus parcel: the order numbers from the delivery notes in the parcel are typed one after the
 * other. Each is checked by G-Track Desktop at once; wrong ones are marked and can be removed.
 */
@Composable
fun ParcelEditor(
    candidate: ScanCandidate,
    onAdd: (String) -> Boolean,
    onRemove: (String) -> Unit,
    onRetry: () -> Unit,
    modifier: Modifier = Modifier,
) {
    var text by rememberSaveable(candidate.parsed.trackingNumber) { mutableStateOf("") }
    var scanning by rememberSaveable { mutableStateOf(false) }
    val add = { if (onAdd(text)) text = "" }
    if (scanning) {
        DocumentScannerDialog(
            known = candidate.parcel.map { it.orderNumber }.toSet(),
            onNumber = onAdd,
            onDone = { scanning = false },
        )
    }

    LazyColumn(
        modifier,
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Text(
                stringResource(R.string.parcel_hint),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
            Spacer(Modifier.height(10.dp))
            Row(verticalAlignment = Alignment.CenterVertically) {
                OutlinedTextField(
                    value = text,
                    onValueChange = { value -> text = value.filter(Char::isDigit) },
                    modifier = Modifier.weight(1f),
                    singleLine = true,
                    label = { Text(stringResource(R.string.parcel_order_label)) },
                    // "Done" adds the number and keeps the keyboard open for the next one.
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number, imeAction = ImeAction.Done),
                    keyboardActions = KeyboardActions(onDone = { add() }),
                )
                Spacer(Modifier.width(8.dp))
                FilledTonalIconButton(onClick = { add() }, enabled = text.isNotEmpty()) {
                    Icon(Icons.Filled.Add, contentDescription = stringResource(R.string.parcel_add))
                }
            }
            Spacer(Modifier.height(10.dp))
            // Scanning is the normal way; typing is for a document the camera can't read.
            Button(onClick = { scanning = true }, modifier = Modifier.fillMaxWidth()) {
                Icon(Icons.Filled.DocumentScanner, contentDescription = null)
                Spacer(Modifier.width(8.dp))
                Text(stringResource(R.string.parcel_scan))
            }
        }
        candidate.parcelError?.let { error ->
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(error.asString(), color = MaterialTheme.colorScheme.error, modifier = Modifier.weight(1f))
                    TextButton(onClick = onRetry) { Text(stringResource(R.string.orders_retry)) }
                }
            }
        }
        // Newest first: the one just typed is right under the field.
        val entries = candidate.parcel.asReversed()
        itemsIndexed(entries, key = { _, entry -> entry.orderNumber }) { _, entry ->
            ParcelEntryCard(entry, checking = entry.check == null && candidate.parcelError == null,
                onRemove = { onRemove(entry.orderNumber) })
        }
    }
}

@Composable
private fun ParcelEntryCard(entry: ParcelEntry, checking: Boolean, onRemove: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val check = entry.check
    val failed = check != null && !check.ok
    OutlinedCard(
        modifier = Modifier.fillMaxWidth(),
        border = BorderStroke(if (failed) 2.dp else 1.dp, if (failed) colors.error else colors.outlineVariant),
    ) {
        Row(Modifier.padding(start = 16.dp, top = 8.dp, bottom = 8.dp), verticalAlignment = Alignment.CenterVertically) {
            when {
                checking -> CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                failed -> Icon(Icons.Filled.Warning, contentDescription = null, tint = colors.error)
                check != null -> Icon(Icons.Filled.CheckCircle, contentDescription = null, tint = colors.primary)
                else -> Spacer(Modifier.size(24.dp))
            }
            Spacer(Modifier.width(12.dp))
            Column(Modifier.weight(1f)) {
                Text(entry.orderNumber, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
                val detail = when {
                    checking -> stringResource(R.string.parcel_checking)
                    check == null -> ""
                    !check.ok -> check.message.orEmpty()
                    else -> buildString {
                        append(stringResource(R.string.parcel_order_ok, check.galaxusOrderId, check.zip, check.city, check.items))
                        check.date?.let { append(" · ").append(formatIsoDate(it)) }
                        if (check.status == "already") append(" · ").append(stringResource(R.string.parcel_order_already))
                    }
                }
                if (detail.isNotEmpty()) {
                    Text(
                        detail,
                        style = MaterialTheme.typography.bodyMedium,
                        color = if (failed) colors.error else colors.onSurfaceVariant,
                    )
                }
            }
            IconButton(onClick = onRemove) {
                Icon(Icons.Filled.Delete, contentDescription = stringResource(R.string.parcel_remove))
            }
        }
    }
}

@Composable
fun ParcelActionBar(candidate: ScanCandidate, onAssign: () -> Unit, onAssignLater: () -> Unit) {
    val entries = candidate.parcel
    val wrong = entries.count { it.check?.ok == false }
    var confirm by remember { mutableStateOf(false) }
    if (confirm) {
        AlertDialog(
            onDismissRequest = { confirm = false },
            title = { Text(stringResource(R.string.parcel_confirm_title)) },
            text = {
                Text(stringResource(R.string.parcel_confirm_message, candidate.parsed.trackingNumber, entries.size,
                    entries.joinToString(", ") { it.orderNumber }))
            },
            confirmButton = {
                TextButton(onClick = { confirm = false; onAssign() }) { Text(stringResource(R.string.scan_assign)) }
            },
            dismissButton = {
                TextButton(onClick = { confirm = false }) { Text(stringResource(R.string.scan_cancel)) }
            },
        )
    }
    Surface(tonalElevation = 3.dp) {
        Column(Modifier
            .fillMaxWidth()
            .padding(16.dp)) {
            Text(
                when {
                    entries.isEmpty() -> stringResource(R.string.parcel_summary_empty)
                    wrong > 0 -> stringResource(R.string.parcel_summary_errors, wrong, entries.size)
                    else -> stringResource(R.string.parcel_summary_ready, entries.size)
                },
                style = MaterialTheme.typography.bodyMedium,
                color = if (wrong > 0) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
            )
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = onAssignLater, modifier = Modifier.weight(1f)) {
                    Text(stringResource(R.string.scan_assign_later))
                }
                Button(
                    onClick = { confirm = true },
                    enabled = candidate.parcelReady && !candidate.assigning,
                    modifier = Modifier.weight(2f),
                ) {
                    if (candidate.assigning) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    } else {
                        Text(stringResource(R.string.parcel_assign, entries.size))
                    }
                }
            }
        }
    }
}
