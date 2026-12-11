package com.softwaare.trackingnumber.kiosk

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class KioskPinTest {
    @Test
    fun rightPinMatchesWrongDoesNot() {
        val stored = KioskPin.hash("4711")
        assertTrue(KioskPin.matches("4711", stored))
        assertFalse(KioskPin.matches("4712", stored))
        assertFalse(KioskPin.matches("4711", ""))
        assertFalse(stored.contains("4711"))
    }

    @Test
    fun sameSaltSameHashNewSaltEachTime() {
        assertEquals(KioskPin.hash("1234", "ab"), KioskPin.hash("1234", "ab"))
        assertNotEquals(KioskPin.hash("1234"), KioskPin.hash("1234"))
    }

    @Test
    fun onlyFourToEightDigits() {
        assertTrue(KioskPin.isValid("1234"))
        assertTrue(KioskPin.isValid("12345678"))
        assertFalse(KioskPin.isValid("123"))
        assertFalse(KioskPin.isValid("123456789"))
        assertFalse(KioskPin.isValid("12a4"))
    }

    @Test
    fun fiveWrongPinsLockForAMinuteThenLonger() {
        var now = 0L
        val attempts = PinAttempts { now }
        repeat(4) { attempts.failed() }
        assertEquals(0, attempts.waitMillis())
        attempts.failed()
        assertEquals(60_000, attempts.waitMillis())
        now = 60_000
        assertEquals(0, attempts.waitMillis())
        attempts.failed()
        assertEquals(120_000, attempts.waitMillis())
        attempts.succeeded()
        assertEquals(0, attempts.waitMillis())
    }
}
