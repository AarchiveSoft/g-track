package com.softwaare.trackingnumber.scan

import androidx.annotation.StringRes
import com.softwaare.trackingnumber.R

/**
 * Carrier guess derived from the number's shape. This is a heuristic for display/sorting only;
 * many carriers use plain digit runs that cannot be told apart, those stay [UNKNOWN].
 */
enum class Carrier(@param:StringRes val displayName: Int) {
    SWISS_POST(R.string.carrier_swiss_post),
    UPS(R.string.carrier_ups),
    DHL(R.string.carrier_dhl),
    DPD(R.string.carrier_dpd),
    USPS(R.string.carrier_usps),
    AMAZON(R.string.carrier_amazon),
    POSTAL_S10(R.string.carrier_postal_s10),
    SSCC(R.string.carrier_sscc),
    UNKNOWN(R.string.carrier_unknown),
}

data class ParsedTrackingNumber(
    val trackingNumber: String,
    val carrier: Carrier,
    val rawValue: String,
    /** DPD label barcodes only: the 3-character service code (e.g. "328"); tells Classic from Comfort. */
    val serviceCode: String? = null,
)

/**
 * Turns the raw content of a parcel-label barcode into a normalized tracking number.
 * Returns null for content that does not look like a tracking number (e.g. product barcodes
 * or URLs without a recognizable number), so the scanner keeps looking.
 */
object TrackingNumberParser {

    private const val MIN_LENGTH = 8
    private const val MAX_LENGTH = 40
    /** Every known tracking number format is mostly digits; rejects plain words read from QR codes. */
    private const val MIN_DIGITS = 6

    /** AIM symbology identifiers some scanners prepend (e.g. "]C1" for GS1-128). */
    private val SYMBOLOGY_PREFIX = Regex("^\\](C1|C0|d2|Q3|e0)")
    private val WHITESPACE_AND_CONTROL = Regex("[\\s\\p{Cntrl}]")
    private val PLAIN_NUMBER = Regex("^[A-Z0-9]{$MIN_LENGTH,$MAX_LENGTH}$")

    /**
     * DPD label barcode: '%' + 7-char destination postcode + 14-digit parcel number + 3 service + 3 country.
     * The 2D (Aztec) code on the same label carries this string followed by more fields, so it is
     * searched for rather than matched against the whole content.
     */
    private val DPD_LABEL = Regex("%[0-9A-Z]{7}(\\d{14})([0-9A-Z]{3})[0-9A-Z]{3}")

    /** USPS IMpb: GS1 AI 420 + ZIP (5 or 9 digits) followed by the 22-digit tracking number. */
    private val USPS_420 = Regex("^420(?:\\d{5}|\\d{9})(9[1-5]\\d{20})$")

    private val classifiers: List<Pair<Carrier, Regex>> = listOf(
        // Our two real carriers first. Same rules as G-Track Desktop (gtrack/carriers.py), which uses
        // them later for tracking links in customer notifications.
        // Swiss Post parcels: 18 digits starting with 99 (ours start with 9937).
        Carrier.SWISS_POST to Regex("^99\\d{16}$"),
        // DPD parcel number: 14 digits (the long DPD label barcode is handled by DPD_LABEL above).
        Carrier.DPD to Regex("^\\d{14}$"),
        Carrier.UPS to Regex("^1Z[0-9A-Z]{16}$"),
        Carrier.DHL to Regex("^(JJD\\d{18,20}|JVGL\\d{9,20}|00340434\\d{12})$"),
        Carrier.AMAZON to Regex("^TBA\\d{12}$"),
        Carrier.POSTAL_S10 to Regex("^[A-Z]{2}\\d{9}[A-Z]{2}$"),
        Carrier.USPS to Regex("^9[1-5]\\d{20}$"),
        Carrier.SSCC to Regex("^00\\d{18}$"),
    )

    /** Patterns distinctive enough to be pulled out of longer structured content (QR / DataMatrix / URLs). */
    private val embedded: List<Pair<Carrier, Regex>> = listOf(
        Carrier.UPS to Regex("1Z[0-9A-Z]{16}"),
        Carrier.DHL to Regex("JJD\\d{18,20}|00340434\\d{12}"),
        Carrier.AMAZON to Regex("TBA\\d{12}"),
        Carrier.POSTAL_S10 to Regex("(?<![A-Z0-9])[A-Z]{2}\\d{9}[A-Z]{2}(?![A-Z0-9])"),
    )

    /**
     * @param lenient set for manually typed input: hyphens are ignored as well as whitespace.
     */
    fun parse(raw: String, lenient: Boolean = false): ParsedTrackingNumber? {
        val trimmed = raw.trim().replace(SYMBOLOGY_PREFIX, "")
        if (trimmed.isEmpty()) return null

        DPD_LABEL.find(trimmed.uppercase())?.let {
            return ParsedTrackingNumber(it.groupValues[1], Carrier.DPD, raw, serviceCode = it.groupValues[2])
        }

        var cleaned = trimmed.replace(WHITESPACE_AND_CONTROL, "").uppercase()
        if (lenient) cleaned = cleaned.replace("-", "")

        USPS_420.matchEntire(cleaned)?.let {
            return ParsedTrackingNumber(it.groupValues[1], Carrier.USPS, raw)
        }

        if (PLAIN_NUMBER.matches(cleaned) && cleaned.count(Char::isDigit) >= MIN_DIGITS) {
            return ParsedTrackingNumber(cleaned, classify(cleaned), raw)
        }

        for ((carrier, regex) in embedded) {
            regex.find(cleaned)?.let { return ParsedTrackingNumber(it.value, carrier, raw) }
        }
        return null
    }

    fun classify(number: String): Carrier =
        classifiers.firstOrNull { (_, regex) -> regex.matches(number) }?.first ?: Carrier.UNKNOWN
}
