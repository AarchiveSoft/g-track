package com.softwaare.trackingnumber.ui.scan

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedCard
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.orders.OrderSummary
import com.softwaare.trackingnumber.ui.formatIsoDate

@Composable
fun OrderCard(order: OrderSummary, selected: Boolean, alreadyAssigned: Boolean, onClick: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    OutlinedCard(
        onClick = onClick,
        modifier = Modifier.fillMaxWidth(),
        border = BorderStroke(
            width = if (selected) 2.dp else 1.dp,
            color = if (selected) colors.primary else colors.outlineVariant,
        ),
        colors = CardDefaults.outlinedCardColors(
            containerColor = if (selected) colors.primaryContainer else colors.surface,
        ),

    ) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) {
                Text(
                    order.displayName,
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.SemiBold,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis,
                )
                Text(
                    stringResource(R.string.order_number_and_zip, order.orderNumber, order.zip),
                    style = MaterialTheme.typography.bodyMedium,
                    color = colors.onSurfaceVariant,
                )
                Spacer(Modifier.height(8.dp))
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Tag(order.shipping)
                    if (alreadyAssigned) {
                        Tag(stringResource(R.string.order_already_assigned), colors.errorContainer)
                    } else if (order.trackingNumbers.isNotEmpty()) {
                        Tag(stringResource(R.string.order_existing_numbers, order.trackingNumbers.size))
                    }
                }
            }
            Column(horizontalAlignment = Alignment.End) {
                order.date?.let {
                    Text(formatIsoDate(it), style = MaterialTheme.typography.labelMedium, color = colors.onSurfaceVariant)
                }
                if (selected) {
                    Spacer(Modifier.height(8.dp))
                    Icon(Icons.Filled.CheckCircle, contentDescription = null, tint = colors.primary)
                }
            }
        }
    }
}

@Composable
private fun Tag(text: String, background: Color = MaterialTheme.colorScheme.secondaryContainer) {
    Surface(color = background, shape = RoundedCornerShape(6.dp)) {
        Text(
            text,
            style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 3.dp),
        )
    }
}
