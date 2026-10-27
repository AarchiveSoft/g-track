package com.softwaare.trackingnumber.delivery

import android.os.Build
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.settings.AppSettings
import com.softwaare.trackingnumber.settings.SmtpSecurity
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Properties
import javax.mail.Authenticator
import javax.mail.Message
import javax.mail.MessagingException
import javax.mail.PasswordAuthentication
import javax.mail.Session
import javax.mail.Transport
import javax.mail.internet.InternetAddress
import javax.mail.internet.MimeMessage

/**
 * Fallback channel: emails the tracking number straight from the phone via SMTP, without user
 * interaction. The subject carries a fixed "[TRACKING]" prefix so mails can be filtered or parsed
 * automatically later on.
 */
class EmailChannel : DeliveryChannel {

    override val id = "email"
    override val displayName = "Email"

    override fun isConfigured(settings: AppSettings) =
        settings.emailEnabled && settings.smtpHost.isNotBlank() && settings.emailTo.isNotBlank() &&
            (settings.emailFrom.isNotBlank() || settings.smtpUser.isNotBlank())

    override suspend fun deliver(scan: ScanEntity, settings: AppSettings): DeliveryResult {
        val scannedAt = TIME_FORMAT.format(Instant.ofEpochMilli(scan.scannedAt))
        val body = buildString {
            appendLine(scan.trackingNumber)
            appendLine()
            appendLine("Carrier (guess): ${scan.carrier}")
            appendLine("Scanned at:      $scannedAt")
            appendLine("Device:          ${settings.deviceName.ifBlank { Build.MODEL }}")
            appendLine("Barcode format:  ${scan.barcodeFormat}")
            appendLine("Scan id:         ${scan.uuid}")
        }
        return send(settings, "[TRACKING] ${scan.trackingNumber}", body)
    }

    suspend fun sendTest(settings: AppSettings): DeliveryResult =
        send(settings, "[TRACKING] Test message", "Email delivery from the Tracking Scanner app works.")

    private suspend fun send(settings: AppSettings, subject: String, text: String): DeliveryResult =
        withContext(Dispatchers.IO) {
            try {
                val session = Session.getInstance(smtpProperties(settings), authenticator(settings))
                val message = MimeMessage(session).apply {
                    setFrom(InternetAddress(settings.emailFrom.ifBlank { settings.smtpUser }))
                    setRecipients(Message.RecipientType.TO, InternetAddress.parse(settings.emailTo))
                    setSubject(subject, "UTF-8")
                    setText(text, "UTF-8")
                }
                Transport.send(message)
                DeliveryResult.Success
            } catch (e: MessagingException) {
                DeliveryResult.Failure("Email failed: ${e.message ?: e.javaClass.simpleName}")
            }
        }

    private fun smtpProperties(settings: AppSettings) = Properties().apply {
        put("mail.smtp.host", settings.smtpHost)
        put("mail.smtp.port", settings.smtpPort.toString())
        put("mail.smtp.auth", settings.smtpUser.isNotBlank().toString())
        put("mail.smtp.connectiontimeout", TIMEOUT_MS)
        put("mail.smtp.timeout", TIMEOUT_MS)
        put("mail.smtp.writetimeout", TIMEOUT_MS)
        when (settings.smtpSecurity) {
            SmtpSecurity.STARTTLS -> {
                put("mail.smtp.starttls.enable", "true")
                put("mail.smtp.starttls.required", "true")
            }
            SmtpSecurity.SSL -> put("mail.smtp.ssl.enable", "true")
            SmtpSecurity.NONE -> Unit
        }
    }

    private fun authenticator(settings: AppSettings): Authenticator? =
        if (settings.smtpUser.isBlank()) null
        else object : Authenticator() {
            override fun getPasswordAuthentication() =
                PasswordAuthentication(settings.smtpUser, settings.smtpPassword)
        }

    private companion object {
        const val TIMEOUT_MS = "15000"
        val TIME_FORMAT: DateTimeFormatter =
            DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm:ss").withZone(ZoneId.systemDefault())
    }
}
