package com.softwaare.trackingnumber.ui.settings

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.SnackbarHost
import androidx.compose.material3.SnackbarHostState
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import androidx.lifecycle.viewmodel.compose.viewModel
import com.softwaare.trackingnumber.settings.SmtpSecurity

@Composable
fun SettingsScreen(modifier: Modifier = Modifier, viewModel: SettingsViewModel = viewModel(factory = SettingsViewModel.Factory)) {
    val saved by viewModel.saved.collectAsStateWithLifecycle()
    val status by viewModel.status.collectAsStateWithLifecycle()
    val busy by viewModel.busy.collectAsStateWithLifecycle()

    val loaded = saved ?: run {
        Box(modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        return
    }
    var draft by remember(loaded) { mutableStateOf(loaded) }

    val snackbarHostState = remember { SnackbarHostState() }
    LaunchedEffect(status) {
        status?.let {
            snackbarHostState.showSnackbar(it)
            viewModel.statusShown()
        }
    }

    Box(modifier.fillMaxSize()) {
        Column(
            Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(8.dp),
        ) {
            Section("General")
            TextSetting("Device name (blank = phone model)", draft.deviceName) { draft = draft.copy(deviceName = it) }
            SwitchSetting("Confirm each scan before sending", draft.confirmBeforeSending) {
                draft = draft.copy(confirmBeforeSending = it)
            }

            Section("Desktop receiver (tried first)")
            SwitchSetting("Send to desktop", draft.desktopEnabled) { draft = draft.copy(desktopEnabled = it) }
            TextSetting("PC address (IP or hostname)", draft.desktopHost, KeyboardType.Uri) {
                draft = draft.copy(desktopHost = it)
            }
            PortSetting(draft.desktopPort) { draft = draft.copy(desktopPort = it) }
            TextSetting("Token (shown by the receiver script)", draft.desktopToken) { draft = draft.copy(desktopToken = it) }
            OutlinedButton(onClick = { viewModel.testDesktop(draft) }, enabled = !busy) { Text("Test connection") }

            Section("Email (fallback)")
            SwitchSetting("Send by email if desktop is unreachable", draft.emailEnabled) {
                draft = draft.copy(emailEnabled = it)
            }
            TextSetting("Send to", draft.emailTo, KeyboardType.Email) { draft = draft.copy(emailTo = it) }
            TextSetting("SMTP server", draft.smtpHost, KeyboardType.Uri) { draft = draft.copy(smtpHost = it) }
            PortSetting(draft.smtpPort) { draft = draft.copy(smtpPort = it) }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                SmtpSecurity.entries.forEach { option ->
                    FilterChip(
                        selected = draft.smtpSecurity == option,
                        onClick = { draft = draft.copy(smtpSecurity = option) },
                        label = { Text(option.name) },
                    )
                }
            }
            TextSetting("SMTP user", draft.smtpUser, KeyboardType.Email) { draft = draft.copy(smtpUser = it) }
            TextSetting("SMTP password", draft.smtpPassword, KeyboardType.Password, isPassword = true) {
                draft = draft.copy(smtpPassword = it)
            }
            TextSetting("Sender address (blank = SMTP user)", draft.emailFrom, KeyboardType.Email) {
                draft = draft.copy(emailFrom = it)
            }
            OutlinedButton(onClick = { viewModel.testEmail(draft) }, enabled = !busy) { Text("Send test email") }

            HorizontalDivider()
            Button(
                onClick = { viewModel.save(draft) },
                enabled = draft != loaded,
                modifier = Modifier.fillMaxWidth(),
            ) { Text("Save") }
        }
        SnackbarHost(snackbarHostState, Modifier.align(Alignment.BottomCenter))
    }
}

@Composable
private fun Section(title: String) {
    Text(title, style = MaterialTheme.typography.titleMedium, modifier = Modifier.padding(top = 12.dp))
}

@Composable
private fun TextSetting(
    label: String,
    value: String,
    keyboardType: KeyboardType = KeyboardType.Text,
    isPassword: Boolean = false,
    onChange: (String) -> Unit,
) {
    OutlinedTextField(
        value = value,
        onValueChange = onChange,
        label = { Text(label) },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = keyboardType),
        visualTransformation = if (isPassword) PasswordVisualTransformation() else VisualTransformation.None,
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun PortSetting(value: Int, onChange: (Int) -> Unit) {
    var text by remember(value) { mutableStateOf(value.toString()) }
    OutlinedTextField(
        value = text,
        onValueChange = { input ->
            text = input.filter(Char::isDigit).take(5)
            text.toIntOrNull()?.takeIf { it in 1..65535 }?.let(onChange)
        },
        label = { Text("Port") },
        singleLine = true,
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun SwitchSetting(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Text(label, Modifier.weight(1f))
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
