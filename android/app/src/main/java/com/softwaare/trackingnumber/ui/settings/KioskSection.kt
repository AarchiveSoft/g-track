package com.softwaare.trackingnumber.ui.settings

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.kiosk.KioskPin

/** Kiosk phone in maintenance (unlocked): switch kiosk back on, PIN, Android settings, remove. */
@Composable
fun KioskSection(
    pinSet: Boolean,
    onLock: () -> Unit,
    onSetPin: (pin: String, lock: Boolean) -> Unit,
    onRemove: () -> Unit,
) {
    val context = LocalContext.current
    var newPin by remember { mutableStateOf<Boolean?>(null) } // null = closed; true = setup (and lock)
    var confirmRemove by remember { mutableStateOf(false) }

    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(
            stringResource(R.string.kiosk_explainer),
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        if (!pinSet) {
            Button(onClick = { newPin = true }, modifier = Modifier.fillMaxWidth()) {
                Text(stringResource(R.string.kiosk_set_pin_and_lock))
            }
        } else {
            Button(onClick = onLock, modifier = Modifier.fillMaxWidth()) { Text(stringResource(R.string.kiosk_lock)) }
            OutlinedButton(onClick = { newPin = false }, modifier = Modifier.fillMaxWidth()) {
                Text(stringResource(R.string.kiosk_change_pin))
            }
        }
        OutlinedButton(
            onClick = { context.startActivity(Intent(Settings.ACTION_SETTINGS).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)) },
            modifier = Modifier.fillMaxWidth(),
        ) { Text(stringResource(R.string.kiosk_android_settings)) }
        TextButton(onClick = { confirmRemove = true }, modifier = Modifier.fillMaxWidth()) {
            Text(stringResource(R.string.kiosk_remove), color = MaterialTheme.colorScheme.error)
        }
    }

    newPin?.let { lock ->
        NewPinDialog(
            onDismiss = { newPin = null },
            onConfirm = { pin ->
                newPin = null
                onSetPin(pin, lock)
            },
        )
    }
    if (confirmRemove) {
        AlertDialog(
            onDismissRequest = { confirmRemove = false },
            title = { Text(stringResource(R.string.kiosk_remove)) },
            text = { Text(stringResource(R.string.kiosk_remove_explainer)) },
            confirmButton = {
                TextButton(onClick = {
                    confirmRemove = false
                    onRemove()
                }) { Text(stringResource(R.string.kiosk_remove_confirm), color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { confirmRemove = false }) { Text(stringResource(R.string.scan_cancel)) } },
        )
    }
}

/** The hidden admin exit: asks for the PIN; `onPin` returns whether it was right. */
@Composable
fun UnlockKioskDialog(onDismiss: () -> Unit, onPin: (String) -> Boolean) {
    var pin by remember { mutableStateOf("") }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.kiosk_unlock_title)) },
        text = { PinField(pin, { pin = it }, stringResource(R.string.kiosk_pin)) },
        confirmButton = {
            TextButton(
                enabled = pin.isNotEmpty(),
                onClick = { if (onPin(pin)) onDismiss() else pin = "" },
            ) { Text(stringResource(R.string.kiosk_unlock)) }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.scan_cancel)) } },
    )
}

@Composable
private fun NewPinDialog(onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    var pin by remember { mutableStateOf("") }
    var repeat by remember { mutableStateOf("") }
    val valid = KioskPin.isValid(pin)
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.kiosk_new_pin_title)) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(
                    stringResource(R.string.kiosk_new_pin_explainer, KioskPin.MIN_LENGTH, KioskPin.MAX_LENGTH),
                    style = MaterialTheme.typography.bodySmall,
                )
                PinField(pin, { pin = it }, stringResource(R.string.kiosk_pin))
                PinField(repeat, { repeat = it }, stringResource(R.string.kiosk_pin_repeat))
            }
        },
        confirmButton = {
            TextButton(enabled = valid && pin == repeat, onClick = { onConfirm(pin) }) {
                Text(stringResource(R.string.kiosk_save_pin))
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text(stringResource(R.string.scan_cancel)) } },
    )
}

@Composable
private fun PinField(value: String, onValueChange: (String) -> Unit, label: String) {
    OutlinedTextField(
        value = value,
        onValueChange = { text -> onValueChange(text.filter(Char::isDigit).take(KioskPin.MAX_LENGTH)) },
        label = { Text(label) },
        singleLine = true,
        visualTransformation = PasswordVisualTransformation(),
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.NumberPassword),
        modifier = Modifier.fillMaxWidth(),
    )
}
