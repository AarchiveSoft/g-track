package com.softwaare.trackingnumber.kiosk

import java.security.MessageDigest
import java.security.SecureRandom

/** The admin PIN that leaves kiosk mode. Stored only as "salt:sha256(salt + pin)". */
object KioskPin {
    const val MIN_LENGTH = 4
    const val MAX_LENGTH = 8

    fun isValid(pin: String): Boolean = pin.length in MIN_LENGTH..MAX_LENGTH && pin.all(Char::isDigit)

    fun hash(pin: String, salt: String = newSalt()): String = "$salt:${sha256(salt + pin)}"

    fun matches(pin: String, stored: String): Boolean {
        val salt = stored.substringBefore(':', missingDelimiterValue = "")
        if (salt.isEmpty()) return false
        return MessageDigest.isEqual(hash(pin, salt).toByteArray(), stored.toByteArray())
    }

    private fun newSalt(): String =
        ByteArray(16).also(SecureRandom()::nextBytes).joinToString("") { "%02x".format(it) }

    private fun sha256(text: String): String =
        MessageDigest.getInstance("SHA-256").digest(text.toByteArray()).joinToString("") { "%02x".format(it) }
}

/** Wrong PINs: after 5 in a row, wait a minute (doubling) before the next try. */
class PinAttempts(private val clock: () -> Long = System::currentTimeMillis) {
    private var failures = 0
    private var lockedUntil = 0L

    /** Milliseconds to wait before another try is accepted; 0 = may try now. */
    fun waitMillis(): Long = (lockedUntil - clock()).coerceAtLeast(0)

    fun failed() {
        failures++
        if (failures >= FREE_TRIES) lockedUntil = clock() + LOCK_MS * (1L shl (failures - FREE_TRIES).coerceAtMost(6))
    }

    fun succeeded() {
        failures = 0
        lockedUntil = 0
    }

    private companion object {
        const val FREE_TRIES = 5
        const val LOCK_MS = 60_000L
    }
}
