package com.softwaare.trackingnumber.scan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class TrackingNumberParserTest {

    private fun assertParsed(raw: String, number: String, carrier: Carrier, lenient: Boolean = false) {
        val parsed = TrackingNumberParser.parse(raw, lenient)
        assertEquals("number for '$raw'", number, parsed?.trackingNumber)
        assertEquals("carrier for '$raw'", carrier, parsed?.carrier)
    }

    @Test fun ups() = assertParsed("1Z999AA10123456784", "1Z999AA10123456784", Carrier.UPS)

    @Test fun dhlJjd() = assertParsed("JJD000390007827167966", "JJD000390007827167966", Carrier.DHL)

    @Test fun dhlSsccWithSymbologyPrefix() =
        assertParsed("]C100340434161234567890", "00340434161234567890", Carrier.DHL)

    @Test fun genericSscc() = assertParsed("00012345678901234567", "00012345678901234567", Carrier.SSCC)

    @Test fun dpdLabelBarcode() =
        assertParsed("%001234501234567890123101276", "01234567890123", Carrier.DPD)

    @Test fun dpdAztecWithMoreFields() =
        assertParsed("%001234501234567890123101276|Muster & Co. AG|Musterweg 1|8000|Zuerich|", "01234567890123", Carrier.DPD)

    @Test fun dpdServiceCode() {
        assertEquals("101", TrackingNumberParser.parse("%001234501234567890123101276")?.serviceCode)
        assertNull(TrackingNumberParser.parse("01234567890123")?.serviceCode)
    }

    @Test fun uspsWithZipPrefixAndGroupSeparator() =
        assertParsed("42012345\u001D9400111899223197428490", "9400111899223197428490", Carrier.USPS)

    @Test fun uspsWithZipPlus4() =
        assertParsed("4201234567899400111899223197428490", "9400111899223197428490", Carrier.USPS)

    @Test fun postalS10() = assertParsed("RR123456789DE", "RR123456789DE", Carrier.POSTAL_S10)

    @Test fun amazon() = assertParsed("TBA123456789012", "TBA123456789012", Carrier.AMAZON)

    @Test fun plainDigitsAreKeptButUnknown() =
        assertParsed(" 1234567890123 ", "1234567890123", Carrier.UNKNOWN)

    @Test fun swissPost() = assertParsed("993710424210010235", "993710424210010235", Carrier.SWISS_POST)

    @Test fun dpdPlainParcelNumber() = assertParsed("06085106201938", "06085106201938", Carrier.DPD)

    @Test fun typedNumbersAreClassifiedToo() =
        assertParsed("0608 5106 2019 38", "06085106201938", Carrier.DPD, lenient = true)

    @Test fun embeddedInUrl() =
        assertParsed("https://example.com/track?id=1Z999AA10123456784&x=1", "1Z999AA10123456784", Carrier.UPS)

    @Test fun manualEntryIgnoresSpacesAndHyphens() =
        assertParsed("1z 999 aa1-0123456784", "1Z999AA10123456784", Carrier.UPS, lenient = true)

    @Test fun rejectsShortAndJunk() {
        assertNull(TrackingNumberParser.parse("12345"))
        assertNull(TrackingNumberParser.parse(""))
        assertNull(TrackingNumberParser.parse("hello world, nothing to see here"))
        assertNull(TrackingNumberParser.parse("ABCDEFGHIJKL"))
    }
}
