package com.softwaare.trackingnumber.orders

import org.json.JSONException
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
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
        assertEquals("none", outcome.mail.status)  // older server: no "mail"
    }

    @Test
    fun mail_parsedFromOutcomeCheckAndPage() {
        val outcome = OrderJson.parseOutcome(
            """{"status": "ok", "orderNumber": "250369", "trackingNumbers": ["993710424210008738"],
                "dryRun": false, "mail": {"status": "pending", "sendAt": "2026-11-02T17:00:00",
                "sentAt": null, "reason": null}}"""
        )
        assertTrue(outcome.mail.isPending)
        assertEquals("2026-11-02T17:00:00", outcome.mail.sendAt)
        assertNull(outcome.mail.sentAt)

        val check = OrderJson.parseCheck(
            """{"status": "ok", "results": [{"orderNumber": "1", "trackingNumber": "2", "status": "present",
                "mail": {"status": "skipped", "sendAt": null, "sentAt": null, "reason": "dpd_comfort"}}]}"""
        )
        assertEquals("dpd_comfort", check[0].mail.reason)

        val page = OrderJson.parsePage(ordersBody.replaceFirst(
            "\"orders\":", "\"mail\": {\"enabled\": true, \"testMode\": true}, \"orders\":"))
        assertTrue(page.mail.enabled && page.mail.testMode)
        assertFalse(OrderJson.parsePage(ordersBody).mail.enabled)
    }

    @Test
    fun orderMail_optional() {
        assertNull(OrderJson.parseOrders(ordersBody)[0].mail)  // no number sent, or emails off
        val marked = OrderJson.parseOrders(ordersBody.replaceFirst(
            "\"orderNumber\":", "\"mail\": {\"possible\": false, \"reason\": \"no_email\"}, \"orderNumber\":"))
        assertTrue(marked[0].mail!!.noEmail)
        assertFalse(marked[0].mail!!.possible)
    }

    @Test
    fun errorMessage_takesServerTextOrNull() {
        assertEquals("Feld voll", OrderJson.errorMessage("""{"status": "error", "message": "Feld voll"}"""))
        assertNull(OrderJson.errorMessage("""{"status": "error"}"""))
        assertNull(OrderJson.errorMessage("<html>Bad Gateway</html>"))
    }

    @Test
    fun galaxusAccess_optional() {
        assertEquals("", OrderJson.parsePage(ordersBody).galaxus)
        assertEquals("optional", OrderJson.parsePage(ordersBody.replaceFirst("{", "{\"galaxus\": \"optional\", ")).galaxus)
    }

    @Test
    fun parcel_parsesCheckedOrders() {
        val result = OrderJson.parseParcel("""
            {"status": "ok", "dryRun": false, "orders": [
              {"orderNumber": "251914", "ok": true, "message": null, "status": null, "addressId": "26864",
               "galaxusOrderId": "214139636", "name": "Digitec Galaxus AG", "street": "Ferroring 23",
               "zip": "5612", "city": "Villmergen", "date": "2026-12-01", "documentType": "invoice", "items": 14},
              {"orderNumber": "999999", "ok": false, "message": "Auftrag 999999 nicht gefunden", "status": null}
            ]}""")
        assertEquals(2, result.orders.size)
        val ok = result.orders[0]
        assertTrue(ok.ok)
        assertEquals("214139636", ok.galaxusOrderId)
        assertEquals(14, ok.items)
        assertNull(ok.message)
        assertNull(ok.status)
        assertFalse(result.orders[1].ok)
        assertEquals("Auftrag 999999 nicht gefunden", result.orders[1].message)
        assertNull(result.orders[1].date)
    }
}
