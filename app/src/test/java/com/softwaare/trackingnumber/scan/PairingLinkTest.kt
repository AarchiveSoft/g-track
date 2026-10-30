package com.softwaare.trackingnumber.scan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class PairingLinkTest {

    @Test
    fun parse_validPairingLink_returnsPairingInfo() {
        val raw = "gtrack://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef&name=My%20Desktop"
        val result = PairingLink.parse(raw)

        assertNotNull(result)
        assertEquals("192.168.1.100", result?.host)
        assertEquals(8080, result?.port)
        assertEquals("0123456789abcdef", result?.token)
        assertEquals("My Desktop", result?.pcName)
        assertEquals("", result?.user)
        assertEquals("", result?.userName)
    }

    @Test
    fun parse_personalLink_returnsUser() {
        val raw = "gtrack://pair?v=1&host=gtrack.local&port=8765&token=0123456789abcdef&name=SRV" +
            "&user=max.muster&userName=Max"
        val result = PairingLink.parse(raw)

        assertEquals("max.muster", result?.user)
        assertEquals("Max", result?.userName)
    }

    @Test
    fun parse_locationLink_returnsLocationAndNoUser() {
        val raw = "gtrack://pair?v=1&host=gtrack.local&port=8765&token=0123456789abcdef" +
            "&location=2&locationName=Z%C3%BCrich"
        val result = PairingLink.parse(raw)

        assertEquals("2", result?.location)
        assertEquals("Zürich", result?.locationName)
        assertEquals("", result?.user)
    }

    @Test
    fun parse_userWithoutName_usesLoginAsUserName() {
        val raw = "gtrack://pair?v=1&host=gtrack.local&port=8765&token=0123456789abcdef&user=f.mueller"
        assertEquals("f.mueller", PairingLink.parse(raw)?.userName)
    }

    @Test
    fun parse_missingName_usesHostAsPcName() {
        val raw = "gtrack://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef"
        val result = PairingLink.parse(raw)

        assertNotNull(result)
        assertEquals("192.168.1.100", result?.pcName)
    }

    @Test
    fun parse_blankName_usesHostAsPcName() {
        val raw1 = "gtrack://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef&name="
        val result1 = PairingLink.parse(raw1)
        assertNotNull(result1)
        assertEquals("192.168.1.100", result1?.pcName)

        val raw2 = "gtrack://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef&name=%20%20"
        val result2 = PairingLink.parse(raw2)
        assertNotNull(result2)
        assertEquals("192.168.1.100", result2?.pcName)
    }

    @Test
    fun parse_invalidPrefix_returnsNull() {
        assertNull(PairingLink.parse("http://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://other?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("GTRACK://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair"))
        assertNull(PairingLink.parse(""))
    }

    @Test
    fun parse_invalidVersion_returnsNull() {
        assertNull(PairingLink.parse("gtrack://pair?v=2&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=0&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1.0&host=192.168.1.100&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?host=192.168.1.100&port=8080&token=0123456789abcdef"))
    }

    @Test
    fun parse_invalidHost_returnsNull() {
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=%20%20&port=8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&port=8080&token=0123456789abcdef"))
    }

    @Test
    fun parse_invalidPort_returnsNull() {
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&port=abc&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&port=0&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&port=-8080&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&port=65536&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&port=999999999999999999&token=0123456789abcdef"))
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=192.168.1.100&token=0123456789abcdef"))
    }

    @Test
    fun parse_portBoundaryValues_returnsPairingInfo() {
        val minPort = PairingLink.parse("gtrack://pair?v=1&host=localhost&port=1&token=0123456789abcdef")
        assertNotNull(minPort)
        assertEquals(1, minPort?.port)

        val maxPort = PairingLink.parse("gtrack://pair?v=1&host=localhost&port=65535&token=0123456789abcdef")
        assertNotNull(maxPort)
        assertEquals(65535, maxPort?.port)
    }

    @Test
    fun parse_invalidToken_returnsNull() {
        // Too short (< 8 hex chars)
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=1234567"))
        // Too long (> 64 hex chars)
        val token65 = "0".repeat(65)
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=$token65"))
        // Non-hex chars
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=0123456789abcdeg"))
        // Uppercase hex chars (Regex specifies lowercase [0-9a-f])
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=0123456789ABCDEF"))
        // Mixed case hex chars
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=0123456789aBcDeF"))
        // Missing token
        assertNull(PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080"))
    }

    @Test
    fun parse_tokenBoundaryLengths_returnsPairingInfo() {
        // Min token length (8 hex chars)
        val minTokenResult = PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=01234567")
        assertNotNull(minTokenResult)
        assertEquals("01234567", minTokenResult?.token)

        // Max token length (64 hex chars)
        val token64 = "a".repeat(64)
        val maxTokenResult = PairingLink.parse("gtrack://pair?v=1&host=localhost&port=8080&token=$token64")
        assertNotNull(maxTokenResult)
        assertEquals(token64, maxTokenResult?.token)
    }

    @Test
    fun parse_urlEncodedValues_decodesCorrectly() {
        val raw = "gtrack://pair?v=1&host=192.168.1.100&port=8080&token=0123456789abcdef&name=John%27s%20Workstation%20%26%20Laptop"
        val result = PairingLink.parse(raw)

        assertNotNull(result)
        assertEquals("John's Workstation & Laptop", result?.pcName)
    }

    @Test
    fun parse_differentParameterOrders_returnsPairingInfo() {
        val raw = "gtrack://pair?token=0123456789abcdef&port=8080&name=Desktop&v=1&host=10.0.0.1"
        val result = PairingLink.parse(raw)

        assertNotNull(result)
        assertEquals("10.0.0.1", result?.host)
        assertEquals(8080, result?.port)
        assertEquals("0123456789abcdef", result?.token)
        assertEquals("Desktop", result?.pcName)
    }

    @Test
    fun parse_extraAndEmptyParameters_handledCorrectly() {
        val raw = "gtrack://pair?v=1&host=10.0.0.1&port=8080&token=0123456789abcdef&flag&extra=value"
        val result = PairingLink.parse(raw)

        assertNotNull(result)
        assertEquals("10.0.0.1", result?.host)
        assertEquals(8080, result?.port)
        assertEquals("0123456789abcdef", result?.token)
        assertEquals("10.0.0.1", result?.pcName)
    }

    @Test
    fun pairingInfo_dataClassFunctionality() {
        val info1 = PairingInfo("192.168.1.1", 8080, "0123456789abcdef", "My PC", "usr", "John")
        val info2 = PairingInfo("192.168.1.1", 8080, "0123456789abcdef", "My PC", "usr", "John")
        val info3 = PairingInfo("192.168.1.2", 8080, "0123456789abcdef", "Other PC")

        assertEquals(info1, info2)
        assertNotEquals(info1, info3)
        assertEquals("usr", info1.user)
        assertEquals("John", info1.userName)
        assertEquals("", info3.user)
        assertEquals("", info3.userName)

        // Destructuring
        val (host, port, token, pcName) = info1
        assertEquals("192.168.1.1", host)
        assertEquals(8080, port)
        assertEquals("0123456789abcdef", token)
        assertEquals("My PC", pcName)

        // Copy and toString
        val copied = info1.copy(pcName = "New PC")
        assertEquals("New PC", copied.pcName)
        assertTrue(info1.toString().contains("192.168.1.1"))
    }
}
