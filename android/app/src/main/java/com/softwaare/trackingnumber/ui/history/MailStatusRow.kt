package com.softwaare.trackingnumber.ui.history


import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Email
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.orders.MailStatus
import java.time.LocalDateTime
import java.time.format.DateTimeFormatter

@Composable
fun MailStatusRow(mail: MailStatus, cancelling: Boolean, onCancel: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val text = when (mail.status) {
        "pending" -> stringResource(R.string.history_mail_pending, timeOf(mail.sendAt))
        "sent" -> stringResource(R.string.history_mail_sent)
        "cancelled" -> stringResource(R.string.history_mail_cancelled)
        "failed" -> stringResource(R.string.history_mail_failed)
        "skipped" -> stringResource(R.string.history_mail_skipped, skipReason(mail.reason))
        else -> return
    }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        Icon(
            Icons.Filled.Email,
            contentDescription = null,
            tint = colors.onSurfaceVariant,
            modifier = Modifier.size(18.dp),
        )
        Spacer(Modifier.width(6.dp))
        Text(
            text,
            style = MaterialTheme.typography.bodySmall,
            color = if (mail.status == "failed") colors.error else colors.onSurfaceVariant,
            modifier = Modifier.weight(1f),
        )
        if (mail.isPending) {
            if (cancelling) {
                CircularProgressIndicator(Modifier.size(18.dp), strokeWidth = 2.dp)
            } else {
                TextButton(onClick = onCancel) {
                    Text(stringResource(R.string.history_mail_stop))
                }
            }
        }
    }
}

@Composable
private fun skipReason(reason: String?): String = when (reason) {
    "no_email" -> stringResource(R.string.history_mail_reason_no_email)
    "dpd_comfort" -> stringResource(R.string.history_mail_reason_dpd_comfort)
    else -> stringResource(R.string.history_mail_reason_other)
}

private fun timeOf(iso: String?): String = iso?.let {
    runCatching {
        LocalDateTime.parse(it).format(DateTimeFormatter.ofPattern("HH:mm"))
    }.getOrNull()
}.orEmpty()