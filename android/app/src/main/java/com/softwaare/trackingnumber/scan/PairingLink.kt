package com.softwaare.trackingnumber.scan

import java.net.URLDecoder

data class PairingInfo(
    val host: String,
    val port: Int,
    val token: String,
    val pcName: String,
    val user: String = "",
    val userName: String = "",
    /** Shared-device code for a stock location (instead of a user). */
    val location: String = "",
    val locationName: String = "",
)

object PairingLink {
    private const val PREFIX = "gtrack://pair?"
    private val TOKEN = Regex("^[0-9a-f]{8,64}$")

    fun parse(raw: String): PairingInfo? {
        if (!raw.startsWith(PREFIX)) return null
        val params = raw.removePrefix(PREFIX).split("&").associate {
            it.substringBefore("=") to URLDecoder.decode(it.substringAfter("=", ""), "UTF-8")
        }
        if (params["v"] != "1") return null
        val host = params["host"].orEmpty()
        val port = params["port"]?.toIntOrNull() ?: return null
        val token = params["token"].orEmpty()
        val user = params["user"].orEmpty()
        val userName = params["userName"].orEmpty().ifBlank { user }
        if (host.isBlank() || port !in 1..65535 || !TOKEN.matches(token)) return null
        val location = params["location"].orEmpty()
        val locationName = params["locationName"].orEmpty().ifBlank { location }
        return PairingInfo(
            host, port, token, params["name"].orEmpty().ifBlank { host }, user, userName, location, locationName,
        )
    }
}