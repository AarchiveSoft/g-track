package com.softwaare.trackingnumber.ui.scan

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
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
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.orders.LocationOption
import com.softwaare.trackingnumber.orders.OrderSummary
import com.softwaare.trackingnumber.ui.UiText
import com.softwaare.trackingnumber.ui.asString

/** Show a search field once the list is longer than this. */
private const val SEARCH_THRESHOLD = 5

/**
 * Full-screen order selection after a scan (only with a personal user):
 * header with the scanned number, the user's recent orders, and the action bar.
 */
@Composable
fun AssignScreen(
    candidate: ScanCandidate,
    snackbarHostState: SnackbarHostState,
    onSelect: (OrderSummary) -> Unit,
    onScopeChange: (LocationOption?) -> Unit,
    onRetry: () -> Unit,
    onAssign: (notify: Boolean?) -> Unit,
    onAssignLater: () -> Unit,
    onClose: () -> Unit,
    modifier: Modifier = Modifier,
    onGalaxusMode: (Boolean) -> Unit = {},
    onParcelAdd: (String) -> Boolean = { false },
    onParcelRemove: (String) -> Unit = {},
    onParcelRetry: () -> Unit = {},
    onParcelAssign: () -> Unit = {},
) {
    // The phone's back button / gesture closes this screen instead of leaving the app.
    BackHandler(onBack = onClose)
    // Survives rotation; starts empty for every new scanned number.
    var query by rememberSaveable(candidate.parsed.trackingNumber) { mutableStateOf("") }

    Surface(modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
        Column(Modifier.fillMaxSize()) {
            Surface(tonalElevation = 2.dp) {
                Row(Modifier
                    .fillMaxWidth()
                    .padding(16.dp), verticalAlignment = Alignment.Top) {
                    Box(Modifier.weight(1f)) { ScanDetails(candidate) }
                    IconButton(onClick = onClose) {
                        Icon(Icons.Filled.Close, contentDescription = stringResource(R.string.scan_rescan))
                    }
                }
            }

            // Galaxus access: one number for several Galaxus orders (typed from the delivery notes).
            if (candidate.galaxusAvailable) {
                Row(
                    Modifier
                        .fillMaxWidth()
                        .padding(start = 16.dp, end = 16.dp, top = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    FilterChip(
                        selected = !candidate.galaxusMode,
                        onClick = { onGalaxusMode(false) },
                        label = { Text(stringResource(R.string.assign_mode_orders)) },
                    )
                    FilterChip(
                        selected = candidate.galaxusMode,
                        onClick = { onGalaxusMode(true) },
                        label = { Text(stringResource(R.string.assign_mode_galaxus)) },
                    )
                }
            }

            if (candidate.galaxusMode) {
                Box(Modifier
                    .weight(1f)
                    .fillMaxWidth()) {
                    ParcelEditor(candidate, onParcelAdd, onParcelRemove, onParcelRetry, Modifier.fillMaxSize())
                    SnackbarHost(snackbarHostState, Modifier.align(Alignment.BottomCenter))
                }
                ParcelActionBar(candidate, onParcelAssign, onAssignLater)
            } else {
                // Personal phones only: switch to a location's orders (e.g. saved for a colleague).
                if (candidate.availableLocations.isNotEmpty()) {
                    Box(Modifier
                        .fillMaxWidth()
                        .padding(horizontal = 16.dp, vertical = 8.dp)) {
                        ScopeChips(
                            options = candidate.availableLocations,
                            current = candidate.scopeLocation,
                            onSelect = onScopeChange,
                        )
                    }
                }

                Box(Modifier
                    .weight(1f)
                    .fillMaxWidth()) {
                    when (val orders = candidate.orders) {
                        OrdersState.NotPaired -> Unit
                        OrdersState.Loading -> CircularProgressIndicator(Modifier.align(Alignment.Center))
                        is OrdersState.Failed -> LoadFailed(orders.message, onRetry, onAssignLater, Modifier.align(Alignment.Center))
                        is OrdersState.Loaded -> OrderList(
                            orders = orders.orders,
                            query = query,
                            onQueryChange = { query = it },
                            selected = candidate.selected,
                            trackingNumber = candidate.parsed.trackingNumber,
                            onSelect = onSelect,
                        )
                    }
                    SnackbarHost(snackbarHostState, Modifier.align(Alignment.BottomCenter))
                }

                ActionBar(candidate, onAssign, onAssignLater)
            }
        }
    }
}

@Composable
private fun OrderList(
    orders: List<OrderSummary>,
    query: String,
    onQueryChange: (String) -> Unit,
    selected: OrderSummary?,
    trackingNumber: String,
    onSelect: (OrderSummary) -> Unit,
) {
    // Recomputed only when the list or the search text changes.
    val visible = remember(orders, query) { orders.filter { it.matches(query) } }

    // LazyColumn only builds the rows that are on screen, and scrolls by itself.
    LazyColumn(
        contentPadding = PaddingValues(16.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        if (orders.size > SEARCH_THRESHOLD) {
            item {
                OutlinedTextField(
                    value = query,
                    onValueChange = onQueryChange,
                    modifier = Modifier.fillMaxWidth(),
                    singleLine = true,
                    leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
                    placeholder = { Text(stringResource(R.string.orders_search_hint)) },
                )
            }
        }
        if (visible.isEmpty()) {
            item {
                Text(
                    stringResource(R.string.orders_empty),
                    modifier = Modifier
                        .fillMaxWidth()
                        .padding(top = 32.dp),
                    textAlign = TextAlign.Center,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
        }
        // key = order number: Compose keeps each row's state attached to "its" order when the list filters.
        items(visible, key = { it.orderNumber }) { order ->
            OrderCard(
                order = order,
                selected = order == selected,
                alreadyAssigned = trackingNumber in order.trackingNumbers,
                onClick = { onSelect(order) },
            )
        }
    }
}

private fun OrderSummary.matches(query: String): Boolean =
    query.isBlank() || listOf(orderNumber, firstName, lastName, zip).any { it.contains(query.trim(), ignoreCase = true) }

@Composable
private fun LoadFailed(message: UiText, onRetry: () -> Unit, onAssignLater: () -> Unit, modifier: Modifier) {
    Column(modifier.padding(32.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        Text(message.asString(), color = MaterialTheme.colorScheme.error, textAlign = TextAlign.Center)
        Spacer(Modifier.height(16.dp))
        Button(onClick = onRetry) { Text(stringResource(R.string.orders_retry)) }
        Spacer(Modifier.height(8.dp))
        OutlinedButton(onClick = onAssignLater) { Text(stringResource(R.string.scan_assign_later)) }
    }
}

@Composable
private fun ActionBar(candidate: ScanCandidate, onAssign: (notify: Boolean?) -> Unit, onAssignLater: () -> Unit) {
    val selected = candidate.selected
    // "E-Mail manuell prüfen" is on: ask about the customer email before assigning.
    var askMail by remember { mutableStateOf(false) }
    if (askMail) {
        AlertDialog(
            onDismissRequest = { askMail = false },
            title = { Text(stringResource(R.string.scan_mail_question_title)) },
            text = { Text(stringResource(R.string.scan_mail_question_message)) },
            confirmButton = {
                TextButton(onClick = { askMail = false; onAssign(true)}) {
                    Text(stringResource(R.string.scan_mail_send))
                }
            },
            dismissButton = {
                TextButton(onClick = { askMail = false; onAssign(false) }) {
                    Text(stringResource(R.string.scan_mail_dont_send))
                }
            },
        )
    }
    var warnNoEmail by remember { mutableStateOf(false) }
    if (warnNoEmail) {
        AlertDialog(
            onDismissRequest = { warnNoEmail = false },
            title = { Text(stringResource(R.string.scan_mail_no_email_title)) },
            text = { Text(stringResource(R.string.scan_mail_no_email_message)) },
            confirmButton = {
                TextButton(onClick = { warnNoEmail = false; onAssign(false) }) {
                    Text(stringResource(R.string.scan_mail_assign_without))
                }
            },
            dismissButton = {
                TextButton(onClick = { warnNoEmail = false }) {
                    Text(stringResource(R.string.scan_cancel))
                }
            },
        )
    }
    Surface(tonalElevation = 3.dp) {
        Column(Modifier
            .fillMaxWidth()
            .padding(16.dp)) {
            Text(
                if (selected == null) stringResource(R.string.orders_tap_to_select)
                else stringResource(R.string.orders_selected, selected.orderNumber, selected.displayName),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
            )
            Spacer(Modifier.height(10.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = onAssignLater, modifier = Modifier.weight(1f)) {
                    Text(stringResource(R.string.scan_assign_later))
                }
                Button(
                    onClick = {
                        when (candidate.mailPrompt) {
                            MailPrompt.ASK -> askMail = true
                            MailPrompt.NO_EMAIL -> warnNoEmail = true
                            MailPrompt.NONE -> onAssign(null)
                        }
                    },
                    enabled = selected != null && !candidate.assigning,
                    modifier = Modifier.weight(2f),
                ) {
                    if (candidate.assigning) {
                        CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
                    } else {
                        Text(stringResource(R.string.scan_assign))
                    }
                }
            }
        }
    }
}
