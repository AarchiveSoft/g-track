package com.softwaare.trackingnumber.ui.scan

import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Store
import androidx.compose.material3.FilterChip
import androidx.compose.material3.FilterChipDefaults
import androidx.compose.material3.Icon
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.orders.LocationOption


@Composable
fun ScopeChips(
    options: List<LocationOption>,
    current: LocationOption?,
    onSelect: (LocationOption?) -> Unit,
) {
    Row(
        Modifier.horizontalScroll(rememberScrollState()),
        horizontalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        FilterChip(
            selected = current == null,
            onClick = { onSelect(null) },
            label = { Text(stringResource(R.string.scope_mine)) },
            leadingIcon = {
                Icon(
                    Icons.Filled.Person, contentDescription = null, modifier = Modifier.size(
                        FilterChipDefaults.IconSize
                    )
                )
            },
        )
        for (option in options) {
            FilterChip(
                selected = current == option,
                onClick = { onSelect(option) },
                label = { Text(stringResource(R.string.scope_location, option.name)) },
                leadingIcon = {
                    Icon(Icons.Filled.Store, contentDescription = null, modifier = Modifier.size(
                        FilterChipDefaults.IconSize))
                },
            )
        }
    }


}
