package com.softwaare.trackingnumber.orders

import org.json.JSONException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** JSON as sent by G-Track Desktop (see its README, "Protocol"). */
class OrderJsonTest {

    private val ordersBody = """
        {"status": "ok", "user": "max.muster", "userName": "Max", "dryRun": true, "orders": [
          {"orderNumber": "250467", "addressId": "4711", "firstName": "", "lastName": "Muster & Co. AG",
           "zip": "8816", "date": "2026-10-23", "documentType": "delivery_note", "shipping": "DPD COMFORT", "trackingNumbers": []},
          {"orderNumber": "250369", "addressId": "815", "firstName": "Anna", "lastName": "Beispiel",
           "zip": "8484", "date": null, "documentType": "invoice", "shipping": "Post ECO", "trackingNumbers": ["993710424210008738"],
           "locations": ["Bern", "Zürich"]}
        ]}
    """.trimIndent()

    @Test
    fun parseOrders_readsAllFields() {
        val orders = OrderJson.parseOrders(ordersBody)

        assertEquals(2, orders.size)
        val second = orders[1]
        assertEquals("250369", second.orderNumber)
        assertEquals("815", second.addressId)
        assertEquals("8484", second.zip)
        assertEquals("Post ECO", second.shipping)
        assertEquals(listOf("993710424210008738"), second.trackingNumbers)
    }

    @Test
    fun parseCheck_readsStatuses() {
        val results = OrderJson.parseCheck(
            """{"status": "ok", "results": [
                {"orderNumber": "250646", "trackingNumber": "993710424210010235", "status": "missing"},
                {"orderNumber": "250498", "trackingNumber": "993710424210009826", "status": "present"}]}"""
        )

        assertEquals(2, results.size)
        assertTrue(results[0].isMissing)
        assertEquals("present", results[1].status)
    }

    @Test
    fun parseOrders_documentType() {
        val orders = OrderJson.parseOrders(ordersBody)

        assertTrue(orders[0].isDeliveryNote)
        assertEquals("invoice", orders[1].documentType)
    }

    @Test
    fun parsePage_availableLocations_optional() {
        assertTrue(OrderJson.parsePage(ordersBody).availableLocations.isEmpty())

        val withLocations = ordersBody.replaceFirst(
            "\"orders\":", "\"availableLocations\": [{\"id\": \"1\", \"name\": \"Bern\"}], \"orders\":")
        val page = OrderJson.parsePage(withLocations)
        assertEquals(listOf(LocationOption("1", "Bern")), page.availableLocations)
        assertEquals(2, page.orders.size)
    }

    @Test
    fun parseOrders_locations_optional() {
        val orders = OrderJson.parseOrders(ordersBody)

        assertEquals(emptyList<String>(), orders[0].locations)  // field missing
        assertEquals(listOf("Bern", "Zürich"), orders[1].locations)
    }

    @Test
    fun displayName_companyWithoutFirstName_hasNoLeadingSpace() {
        val orders = OrderJson.parseOrders(ordersBody)

        assertEquals("Muster & Co. AG", orders[0].displayName)
        assertEquals("Anna Beispiel", orders[1].displayName)
    }

    @Test
    fun parseOrders_missingDate_isNull() {
        assertEquals("2026-10-23", OrderJson.parseOrders(ordersBody)[0].date)
        assertNull(OrderJson.parseOrders(ordersBody)[1].date)
    }

    @Test
    fun parseOrders_emptyList() {
        assertTrue(OrderJson.parseOrders("""{"status": "ok", "orders": []}""").isEmpty())
    }

    @Test(expected = JSONException::class)
    fun parseOrders_unexpectedAnswer_throws() {
        // OrderClient turns this exception into "Ungültige Antwort".
        OrderJson.parseOrders("""{"status": "ok"}""")
    }

    @Test
    fun parseOutcome_readsStatusNumbersAndDryRun() {
        val outcome = OrderJson.parseOutcome(
            """{"status": "dry_run", "orderNumber": "250369",
                "trackingNumbers": ["993710424210008738", "1Z999AA10123456784"], "dryRun": true}"""
        )

        assertEquals("dry_run", outcome.status)
        assertEquals(2, outcome.trackingNumbers.size)
        assertTrue(outcome.dryRun)
    }

    @Test
    fun errorMessage_takesServerTextOrNull() {
        assertEquals("Feld voll", OrderJson.errorMessage("""{"status": "error", "message": "Feld voll"}"""))
        assertNull(OrderJson.errorMessage("""{"status": "error"}"""))
        assertNull(OrderJson.errorMessage("<html>Bad Gateway</html>"))
    }
}
