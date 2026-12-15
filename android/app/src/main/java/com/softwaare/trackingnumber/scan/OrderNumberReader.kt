package com.softwaare.trackingnumber.scan

import kotlin.math.abs

/** One line of text recognised in a camera frame, with its position in pixels. */
data class TextLine(val text: String, val left: Int, val top: Int, val right: Int, val bottom: Int) {
    val centerY: Int get() = (top + bottom) / 2
    val height: Int get() = bottom - top
}

/**
 * Finds GraphicArt's order number (Auftragsnummer) on a photographed delivery note or invoice, in
 * German, English or French:
 *
 * - Delivery notes have it as the headline: "LIEFERSCHEIN Nr. 252528", "DELIVERY No. 252533",
 *   "Bulletin de livraison No. 252534".
 * - Invoices have the invoice number as the headline (never taken) and the order number in the
 *   left-hand block, on the line labelled "Auftragsnummer:" with the number in the next column.
 *   Not needed for Galaxus parcels (invoices are sent separately) and not working on paper yet
 *   (tested 2026-12-15); kept because it does no harm.
 *
 * Customer number, reference and invoice number are never taken. A wrong read is still caught:
 * G-Track Desktop checks every number before anything is assigned.
 */
object OrderNumberReader {

    private const val NUMBER = """([0-9OoIl|]{5,8})"""

    /** Delivery note headline, number on the same line. */
    private val headline = Regex(
        """(?i)\b(?:lieferschein|delivery|bulletin\s+de\s+livraison)\s+(?:nr|no|n°)[.,:]?\s*$NUMBER\b""",
    )

    /** Invoice label "Auftragsnummer:" (English and French wording assumed, not yet seen). The
     *  number usually is a separate line in the next column, sometimes on the same line. */
    private val label = Regex(
        """(?i)^\s*(?:auftragsnummer|auftrags-?nr|order\s*(?:no|nr|number)|n[o°]\.?\s*(?:de\s+)?commande)[.,:]?\s*$NUMBER?\s*$""",
    )

    private val value = Regex("""^\s*$NUMBER\s*$""")

    fun find(lines: List<TextLine>): String? {
        lines.firstNotNullOfOrNull { line -> headline.find(line.text)?.let { digits(it.groupValues[1]) } }?.let { return it }
        for (line in lines) {
            val match = label.find(line.text) ?: continue
            match.groupValues[1].takeIf { it.isNotEmpty() }?.let { digits(it) }?.let { return it }
            // Same row (allowing for a slightly tilted phone), right of the label, nearest first.
            val sameRow = lines
                .filter { it !== line && it.left > line.left && value.matches(it.text) }
                .filter { abs(it.centerY - line.centerY) <= maxOf(line.height, 1) * 6 / 10 }
                .minByOrNull { it.left }
            sameRow?.let { digits(value.find(it.text)!!.groupValues[1]) }?.let { return it }
        }
        return null
    }

    /** OCR sometimes reads 0 as O and 1 as l or I; anything else that isn't a digit means no match. */
    private fun digits(raw: String): String? {
        val fixed = raw.map {
            when (it) {
                'O', 'o' -> '0'
                'I', 'l', '|' -> '1'
                else -> it
            }
        }.joinToString("")
        return fixed.takeIf { s -> s.all(Char::isDigit) && raw.count(Char::isDigit) >= raw.length - 1 }
    }
}
