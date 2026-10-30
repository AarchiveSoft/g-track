package com.softwaare.trackingnumber.ui.history

import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AssignmentTurnedIn
import androidx.compose.material.icons.filled.PendingActions
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.data.ScanEntity


@Composable
fun AssignmentRow(
    scan: ScanEntity,
    canAssign: Boolean,
    undoing: Boolean,
    onUndo: () -> Unit,
    onAssign: () -> Unit,
) {
    val colors = MaterialTheme.colorScheme
    val order = scan.assignedOrder
    val rowModifier = Modifier
        .fillMaxWidth()
        .padding(top = 8.dp)

    when {
        order != null -> Row(rowModifier, verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Filled.AssignmentTurnedIn,
                contentDescription = null,
                tint = colors.primary,
                modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.width(6.dp))
            Text(
                stringResource(
                    R.string.history_assigned_to,
                    order,
                    scan.assignedCustomer.orEmpty()
                ),
                style = MaterialTheme.typography.bodyMedium,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.weight(1f),
            )
            if (undoing) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
            } else {
                TextButton(onClick = onUndo) { Text(stringResource(R.string.history_undo)) }
            }
        }

        canAssign -> Row(rowModifier, verticalAlignment = Alignment.CenterVertically) {
            Icon(
                Icons.Filled.PendingActions,
                contentDescription = null,
                tint = colors.onSurfaceVariant,
                modifier = Modifier.size(18.dp),
            )
            Spacer(Modifier.width(6.dp))
            Text(
                stringResource(R.string.history_not_assigned),
                style = MaterialTheme.typography.bodyMedium,
                color = colors.onSurfaceVariant,
                modifier = Modifier.weight(1f),
            )
            FilledTonalButton(onClick = onAssign) {
                Text(stringResource(R.string.history_assign))
            }
        }
    }
}
