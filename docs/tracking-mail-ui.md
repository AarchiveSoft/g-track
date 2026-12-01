# Tracking emails: the app UI (your part)

The plumbing is in place (settings value, API fields, ViewModel functions). These four steps add what you see.
Every snippet was compiled against the current code. Delete this file once you're done.

## 1. Strings

Add at the end of `values/strings.xml` (before `</resources>`):

```xml
<string name="settings_mail">Tracking emails</string>
<string name="settings_mail_manual_review">Review emails manually</string>
<string name="settings_mail_manual_review_explainer">On: you are asked before every tracking email to the customer. Off: tracking emails are sent automatically at 17:00 (after 17:00, five minutes after assigning). Until then they can be stopped in History.</string>
<string name="scan_mail_question_title">Send tracking link?</string>
<string name="scan_mail_question_message">Should the customer get an email with the tracking link?</string>
<string name="scan_mail_send">Send</string>
<string name="scan_mail_dont_send">Don\'t send</string>
<string name="history_mail_pending">Tracking email at %1$s</string>
<string name="history_mail_sent">Tracking email sent</string>
<string name="history_mail_cancelled">Tracking email stopped</string>
<string name="history_mail_failed">Tracking email could not be sent</string>
<string name="history_mail_skipped">No tracking email: %1$s</string>
<string name="history_mail_reason_no_email">no email address</string>
<string name="history_mail_reason_dpd_comfort">DPD notifies the customer itself</string>
<string name="history_mail_reason_other">not for this shipping method</string>
<string name="history_mail_stop">Stop</string>
```

And in `values-de/strings.xml`:

```xml
<string name="settings_mail">Tracking-Mails</string>
<string name="settings_mail_manual_review">E-Mail manuell prüfen</string>
<string name="settings_mail_manual_review_explainer">Ein: Vor jeder Tracking-Mail an den Kunden wird nachgefragt. Aus: Tracking-Mails werden automatisch um 17:00 versendet (nach 17:00 fünf Minuten nach dem Zuordnen). Bis dahin können sie im Verlauf gestoppt werden.</string>
<string name="scan_mail_question_title">Tracking-Link senden?</string>
<string name="scan_mail_question_message">Soll der Kunde eine E-Mail mit dem Tracking-Link erhalten?</string>
<string name="scan_mail_send">Senden</string>
<string name="scan_mail_dont_send">Nicht senden</string>
<string name="history_mail_pending">Tracking-Mail um %1$s</string>
<string name="history_mail_sent">Tracking-Mail gesendet</string>
<string name="history_mail_cancelled">Tracking-Mail gestoppt</string>
<string name="history_mail_failed">Tracking-Mail konnte nicht gesendet werden</string>
<string name="history_mail_skipped">Keine Tracking-Mail: %1$s</string>
<string name="history_mail_reason_no_email">keine E-Mail-Adresse</string>
<string name="history_mail_reason_dpd_comfort">DPD benachrichtigt selbst</string>
<string name="history_mail_reason_other">nicht für diese Versandart</string>
<string name="history_mail_stop">Stoppen</string>
```

## 2. Settings: the toggle (`ui/settings/SettingsScreen.kt`)

Directly above the version `Text(stringResource(R.string.settings_version, ...))`:

```kotlin
Section(stringResource(R.string.settings_mail))
Row(verticalAlignment = Alignment.CenterVertically) {
    Text(
        stringResource(R.string.settings_mail_manual_review),
        style = MaterialTheme.typography.bodyLarge,
        modifier = Modifier.weight(1f),
    )
    Switch(
        checked = settings.mailManualReview,
        onCheckedChange = viewModel::setMailManualReview,
    )
}
Text(
    stringResource(R.string.settings_mail_manual_review_explainer),
    style = MaterialTheme.typography.bodySmall,
    color = MaterialTheme.colorScheme.onSurfaceVariant,
)
```

New imports: `androidx.compose.foundation.layout.Row`, `androidx.compose.material3.Switch`.

**What happens:** `settings` is the saved state, so the switch always shows what's stored. `setMailManualReview`
saves right away; there's no save button, like the device name.

## 3. Assign screen: the question (`ui/scan/AssignScreen.kt`)

**a)** In `AssignScreen(...)` and in `ActionBar(...)`, change the parameter type:

```kotlin
onAssign: (notify: Boolean?) -> Unit,
```

`ScanScreen` passes `viewModel::assign`; that already fits, because `assign` now takes `notify: Boolean? = null`.

**b)** In `ActionBar`, right after `val selected = candidate.selected`:

```kotlin
// "E-Mail manuell prüfen" is on: ask about the customer email before assigning.
var askMail by remember { mutableStateOf(false) }
if (askMail) {
    AlertDialog(
        onDismissRequest = { askMail = false },
        title = { Text(stringResource(R.string.scan_mail_question_title)) },
        text = { Text(stringResource(R.string.scan_mail_question_message)) },
        confirmButton = {
            TextButton(onClick = { askMail = false; onAssign(true) }) {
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
```

**c)** The *Zuordnen* button's `onClick`:

```kotlin
onClick = { if (candidate.askAboutMail) askMail = true else onAssign(null) },
```

New imports: `androidx.compose.material3.AlertDialog`, `androidx.compose.material3.TextButton`.

**What happens:**
- `candidate.askAboutMail` is only true when the setting is on **and** the server sends emails. With emails off on
  the server, nothing changes for anyone.
- `onAssign(null)` means "decide automatically": the ViewModel then asks for the email whenever the server sends
  them.
- Tapping outside the dialog assigns nothing; the user can tap *Zuordnen* again.

## 4. History: status and "Stoppen"

**a)** New file `ui/history/MailStatusRow.kt`:

```kotlin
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

/** The customer email of an assigned scan: when it goes out, or what happened to it. */
@Composable
fun MailStatusRow(mail: MailStatus, cancelling: Boolean, onCancel: () -> Unit) {
    val colors = MaterialTheme.colorScheme
    val text = when (mail.status) {
        "pending" -> stringResource(R.string.history_mail_pending, timeOf(mail.sendAt))
        "sent" -> stringResource(R.string.history_mail_sent)
        "cancelled" -> stringResource(R.string.history_mail_cancelled)
        "failed" -> stringResource(R.string.history_mail_failed)
        "skipped" -> stringResource(R.string.history_mail_skipped, skipReason(mail.reason))
        else -> return  // "none": no email was asked for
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
                TextButton(onClick = onCancel) { Text(stringResource(R.string.history_mail_stop)) }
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

/** "2026-11-02T17:00:00" → "17:00". */
private fun timeOf(iso: String?): String =
    iso?.let { runCatching { LocalDateTime.parse(it).format(DateTimeFormatter.ofPattern("HH:mm")) }.getOrNull() }
        .orEmpty()
```

**b)** `ui/history/HistoryScreen.kt`, next to `val lost by ...`:

```kotlin
val mail by viewModel.mail.collectAsStateWithLifecycle()
val cancellingMail by viewModel.cancellingMail.collectAsStateWithLifecycle()
```

**c)** In the `ScanRow(...)` call, after `lostInErp = scan.id in lost,`:

```kotlin
mail = mail[scan.id],
cancellingMail = cancellingMail == scan.id,
onCancelMail = { viewModel.cancelMail(scan) },
```

**d)** In `private fun ScanRow(`, after `lostInErp: Boolean,`:

```kotlin
mail: MailStatus?,
cancellingMail: Boolean,
onCancelMail: () -> Unit,
```

**e)** In `ScanRow`, directly after the `AssignmentRow(...)` line (inside the `else` branch):

```kotlin
if (scan.assignedOrder != null && mail != null) {
    MailStatusRow(mail, cancelling = cancellingMail, onCancel = onCancelMail)
}
```

New import: `com.softwaare.trackingnumber.orders.MailStatus`.

**What happens:**
- The status comes from the server, from the same check that finds overwritten numbers each time History opens.
  So it's only as fresh as the last visit to History.
- After *Stoppen* the row turns into "Tracking-Mail gestoppt" straight away.
- If it was already sent, the server's message appears in the snackbar.
