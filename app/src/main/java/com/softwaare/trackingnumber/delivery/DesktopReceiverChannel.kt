package com.softwaare.trackingnumber.delivery

import android.os.Build
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.settings.AppSettings
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.io.IOException
import java.time.Instant

/**
 * Sends scans to the desktop receiver script running on the user's PC in the same network
 * (see desktop-receiver/ReceiveTrackingNumbers.ps1). The receiver writes the number into a file
 * on the desktop and puts it on the clipboard.
 *
 * Protocol: `POST http://host:port/scan` with JSON body and `X-Auth-Token` header,
 * `GET /ping` for the connection test. Any 2xx response counts as delivered.
 */
class DesktopReceiverChannel(private val client: OkHttpClient) : DeliveryChannel {

    override val id = "desktop"
    override val displayName = "Desktop"

    override fun isConfigured(settings: AppSettings) =
        settings.desktopEnabled && settings.desktopHost.isNotBlank() && settings.desktopToken.isNotBlank()

    override suspend fun deliver(scan: ScanEntity, settings: AppSettings): DeliveryResult {
        val body = JSONObject()
            .put("scanId", scan.uuid)
            .put("trackingNumber", scan.trackingNumber)
            .put("carrier", scan.carrier)
            .put("barcodeFormat", scan.barcodeFormat)
            .put("rawValue", scan.rawValue)
            .put("scannedAt", Instant.ofEpochMilli(scan.scannedAt).toString())
            .put("device", settings.deviceName.ifBlank { Build.MODEL })
            .toString()

        val request = Request.Builder()
            .url(baseUrl(settings) + "/scan")
            .header(TOKEN_HEADER, settings.desktopToken)
            .post(body.toRequestBody(JSON))
            .build()
        return execute(request)
    }

    /** Connection test used by the settings screen. */
    suspend fun ping(settings: AppSettings): DeliveryResult {
        if (settings.desktopHost.isBlank()) return DeliveryResult.Failure("No desktop address set")
        val request = Request.Builder()
            .url(baseUrl(settings) + "/ping")
            .header(TOKEN_HEADER, settings.desktopToken)
            .get()
            .build()
        return execute(request)
    }

    private suspend fun execute(request: Request): DeliveryResult = withContext(Dispatchers.IO) {
        try {
            client.newCall(request).execute().use { response ->
                when {
                    response.isSuccessful -> DeliveryResult.Success
                    response.code == 401 -> DeliveryResult.Failure("Desktop rejected the token (HTTP 401)")
                    else -> DeliveryResult.Failure("Desktop answered HTTP ${response.code}")
                }
            }
        } catch (e: IOException) {
            DeliveryResult.Failure("Desktop not reachable: ${e.message ?: e.javaClass.simpleName}")
        } catch (e: IllegalArgumentException) {
            DeliveryResult.Failure("Invalid desktop address: ${e.message}")
        }
    }

    private fun baseUrl(settings: AppSettings) = "http://${settings.desktopHost.trim()}:${settings.desktopPort}"

    private companion object {
        const val TOKEN_HEADER = "X-Auth-Token"
        val JSON = "application/json; charset=utf-8".toMediaType()
    }
}
