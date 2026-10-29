package com.softwaare.trackingnumber.ui.scan

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.res.stringResource
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.orders.OrderSummary
import com.softwaare.trackingnumber.ui.asString

@Composable
fun OrderPicker(
    state: OrdersState,
    selected: OrderSummary?,
    onSelect: (OrderSummary) -> Unit,
    onRetry: () -> Unit,
) {
    when (state) {
        OrdersState.NotPaired -> Unit
        OrdersState.Loading -> Text(stringResource(R.string.orders_loading))
        is OrdersState.Failed -> Text(
            state.message.asString(),
            color = MaterialTheme.colorScheme.error
        )

        is OrdersState.Loaded -> {
            for (order in state.orders) {
                Text("${order.orderNumber} · ${order.displayName} · ${order.zip}")
            }
        }
    }
}
