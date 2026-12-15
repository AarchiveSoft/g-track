package com.softwaare.trackingnumber.scan

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Layouts as on GraphicArt's real documents (positions roughly as in the PDFs, in pixels). */
class OrderNumberReaderTest {

    private fun line(text: String, left: Int, top: Int, width: Int = 120, height: Int = 14) =
        TextLine(text, left, top, left + width, top + height)

    private val invoice = listOf(
        line("Kundennummer:", 50, 250), line("56071", 225, 250, 45),
        line("Bestelldatum:", 50, 270), line("26.11.2026", 225, 270, 75),
        line("Auftragsnummer:", 50, 330), line("251811", 225, 330, 55),
        line("Referenz:", 50, 350), line("432556", 225, 350, 55),
        line("RECHNUNG Nr. 220542", 50, 446, 205, 18),
        line("Zürich, 02.12.2026", 510, 446),
    )

    @Test fun invoiceTakesTheOrderNumberNotTheInvoiceNumber() =
        assertEquals("251811", OrderNumberReader.find(invoice))

    @Test fun invoiceLinesInAnyOrder() =
        assertEquals("251811", OrderNumberReader.find(invoice.reversed()))

    @Test fun invoiceWithLabelAndNumberOnOneLine() =
        assertEquals("251811", OrderNumberReader.find(listOf(line("Auftragsnummer: 251811", 50, 330, 230))))

    @Test fun slightlyTiltedPhoneStillMatchesTheRow() =
        assertEquals("251811", OrderNumberReader.find(listOf(
            line("Auftragsnummer:", 50, 330), line("432556", 225, 346, 55), line("251811", 225, 334, 55),
        )))

    @Test fun deliveryNoteGerman() = assertEquals("252528", OrderNumberReader.find(listOf(
        line("Kundennummer:", 50, 250), line("43183", 225, 250, 45),
        line("LIEFERSCHEIN Nr. 252528", 50, 446, 235, 18),
    )))

    @Test fun deliveryNoteEnglish() = assertEquals("252533", OrderNumberReader.find(listOf(
        line("Customer no:", 50, 250), line("43183", 225, 250, 45),
        line("Delivery date:", 50, 290),
        line("DELIVERY No. 252533", 50, 446, 195, 18),
    )))

    @Test fun deliveryNoteFrench() = assertEquals("252534", OrderNumberReader.find(listOf(
        line("No du client:", 50, 250), line("43183", 225, 250, 45),
        line("Date de la commande:", 50, 270),
        line("Bulletin de livraison No. 252534", 50, 446, 280, 18),
    )))

    @Test fun letterLForOne() =
        assertEquals("252518", OrderNumberReader.find(listOf(line("LIEFERSCHEIN Nr. 2525l8", 50, 446))))

    @Test fun letterOForZero() =
        assertEquals("250828", OrderNumberReader.find(listOf(line("LIEFERSCHEIN Nr. 25O828", 50, 446))))

    @Test fun invoiceWithoutOrderNumberGivesNothing() = assertNull(OrderNumberReader.find(listOf(
        line("Kundennummer:", 50, 250), line("56071", 225, 250, 45),
        line("RECHNUNG Nr. 220542", 50, 446, 205, 18),
    )))

    @Test fun customerAndReferenceAreNeverTaken() = assertNull(OrderNumberReader.find(listOf(
        line("Customer no:", 50, 250), line("43183", 225, 250, 45),
        line("Reference no:", 50, 330), line("432556", 225, 330, 55),
    )))

    @Test fun wordsAreNotNumbers() =
        assertNull(OrderNumberReader.find(listOf(line("LIEFERSCHEIN Nr. Muster", 50, 446))))
}
