package com.softwaare.trackingnumber.kiosk

import android.annotation.SuppressLint
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.net.ConnectivityManager

import android.net.NetworkCapabilities
import android.net.NetworkRequest
import android.net.wifi.WifiConfiguration
import android.net.wifi.WifiManager
import android.os.Build
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.channels.awaitClose
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.callbackFlow
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume

/**
 * Wi-Fi setup inside G-Track for kiosk phones: Android's settings are out of reach in kiosk mode,
 * but staff at a location must be able to join their Wi-Fi. Saving a network from an app is only
 * allowed for the device owner, so all of this works on kiosk phones only.
 */
@Suppress("DEPRECATION") // WifiConfiguration/addNetwork: deprecated for apps, still the device owner's way
class KioskWifi(context: Context, private val kiosk: Kiosk) {

    enum class Security { OPEN, PSK, SAE, UNSUPPORTED }

    data class Network(val ssid: String, val security: Security, val level: Int)

    private val context = context.applicationContext
    private val wifi = this.context.getSystemService(WifiManager::class.java)
    private val connectivity = this.context.getSystemService(ConnectivityManager::class.java)

    val available: Boolean get() = kiosk.isDeviceOwner

    fun isOnWifi(): Boolean =
        connectivity.getNetworkCapabilities(connectivity.activeNetwork)
            ?.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) == true

    /** True while the phone is on a Wi-Fi network. */
    val onWifi: Flow<Boolean> = callbackFlow {
        val networks = mutableSetOf<android.net.Network>()
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: android.net.Network) {
                networks += network
                trySend(true)
            }

            override fun onLost(network: android.net.Network) {
                networks -= network
                trySend(networks.isNotEmpty())
            }
        }
        trySend(isOnWifi())
        connectivity.registerNetworkCallback(
            NetworkRequest.Builder().addTransportType(NetworkCapabilities.TRANSPORT_WIFI).build(), callback,
        )
        awaitClose { connectivity.unregisterNetworkCallback(callback) }
    }.distinctUntilChanged()

    /** Name of the current network, or null (not connected, or Android doesn't tell). */
    fun currentSsid(): String? {
        if (!isOnWifi()) return null
        return wifi.connectionInfo?.ssid?.removeSurrounding("\"")?.takeUnless { it.isBlank() || it == UNKNOWN_SSID }
    }

    /** Networks in range, strongest first, one entry per name. */
    @SuppressLint("MissingPermission") // granted by the device owner in allowWifiSetup()
    suspend fun scan(): List<Network> {
        prepare()
        withTimeoutOrNull(SCAN_TIMEOUT_MS) {
            suspendCancellableCoroutine { cont ->
                val receiver = object : BroadcastReceiver() {
                    override fun onReceive(c: Context, intent: Intent) {
                        runCatching { context.unregisterReceiver(this) }
                        if (cont.isActive) cont.resume(Unit)
                    }
                }
                context.registerReceiver(receiver, IntentFilter(WifiManager.SCAN_RESULTS_AVAILABLE_ACTION))
                cont.invokeOnCancellation { runCatching { context.unregisterReceiver(receiver) } }
                // Android limits scans (4 per 2 minutes); then the last results are used.
                if (!wifi.startScan()) {
                    runCatching { context.unregisterReceiver(receiver) }
                    if (cont.isActive) cont.resume(Unit)
                }
            }
        }
        return runCatching { wifi.scanResults }.getOrDefault(emptyList())
            .filter { it.SSID.isNotBlank() }
            .groupBy { it.SSID }
            .map { (ssid, results) ->
                val best = results.maxBy { it.level }
                Network(ssid, security(best.capabilities), WifiManager.calculateSignalLevel(best.level, 4))
            }
            .sortedByDescending { it.level }
    }

    /** Saves the network (replacing one of the same name) and waits until the phone is on it. */
    @SuppressLint("MissingPermission")
    suspend fun connect(ssid: String, security: Security, password: String): Boolean = withContext(Dispatchers.IO) {
        prepare()
        val quoted = "\"$ssid\""
        runCatching { wifi.configuredNetworks.filter { it.SSID == quoted }.forEach { wifi.removeNetwork(it.networkId) } }
        val config = WifiConfiguration().apply {
            SSID = quoted
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                setSecurityParams(
                    when (security) {
                        Security.OPEN -> WifiConfiguration.SECURITY_TYPE_OPEN
                        Security.SAE -> WifiConfiguration.SECURITY_TYPE_SAE
                        else -> WifiConfiguration.SECURITY_TYPE_PSK
                    },
                )
            } else {
                allowedKeyManagement.set(
                    if (security == Security.OPEN) WifiConfiguration.KeyMgmt.NONE else WifiConfiguration.KeyMgmt.WPA_PSK,
                )
            }
            if (security != Security.OPEN) preSharedKey = "\"$password\""
        }
        val id = wifi.addNetwork(config)
        if (id == -1) return@withContext false
        wifi.enableNetwork(id, true)
        wifi.reconnect()
        withTimeoutOrNull(CONNECT_TIMEOUT_MS) {
            while (currentSsid() != ssid) delay(500)
            true
        } ?: false
    }

    private fun prepare() {
        kiosk.allowWifiSetup()
        if (!wifi.isWifiEnabled) runCatching { wifi.isWifiEnabled = true }
    }

    private fun security(capabilities: String): Security = when {
        "EAP" in capabilities || "WEP" in capabilities -> Security.UNSUPPORTED
        "PSK" in capabilities -> Security.PSK // also WPA2/WPA3 mixed networks
        "SAE" in capabilities -> Security.SAE
        else -> Security.OPEN
    }

    private companion object {
        const val UNKNOWN_SSID = "<unknown ssid>"
        const val SCAN_TIMEOUT_MS = 10_000L
        const val CONNECT_TIMEOUT_MS = 20_000L
    }
}
