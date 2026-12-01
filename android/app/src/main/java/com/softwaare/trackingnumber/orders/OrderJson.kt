package com.softwaare.trackingnumber.orders

import org.json.JSONArray
import org.json.JSONObject

object OrderJson {
    fun parseOrders(body: String): List<OrderSummary> {
        val array = JSONObject(body).getJSONArray("orders")
        return List(array.length()) { i -> parseOrder(array.getJSONObject(i))}
    }

    /** Orders plus the switchable locations (missing for shared/location phones → empty list). */
    fun parsePage(body: String): OrderPage {
        val locations = JSONObject(body).optJSONArray("availableLocations")
        return OrderPage(
            orders = parseOrders(body),
            mail = parseMailState(JSONObject(body).optJSONObject("mail")),
            galaxus = JSONObject(body).optString("galaxus"),
            availableLocations = if (locations == null) emptyList() else List(locations.length()) { i ->
                val loc = locations.getJSONObject(i)
                LocationOption(loc.getString("id"), loc.getString("name"))
            },
        )
    }

    fun parseCheck(body: String): List<CheckResult> {
        val array = JSONObject(body).getJSONArray("results")
        return List(array.length()) { i ->
            val r = array.getJSONObject(i)
            CheckResult(r.getString("orderNumber"), r.getString("trackingNumber"), r.getString("status"),
                parseMail(r.optJSONObject("mail")))
        }
    }

    fun parseOutcome(body: String): AssignOutcome {
        val json = JSONObject(body)
        return AssignOutcome(json.getString("status"),
            json.getJSONArray("trackingNumbers").toStrings(),
            json.optBoolean("dryRun"),
            parseMail(json.optJSONObject("mail")))
    }

    /** Answer of POST /galaxus/check and /galaxus/assign. */
    fun parseParcel(body: String): ParcelResult {
        val json = JSONObject(body)
        val array = json.getJSONArray("orders")
        return ParcelResult(
            orders = List(array.length()) { i ->
                val o = array.getJSONObject(i)
                ParcelOrder(
                    orderNumber = o.getString("orderNumber"),
                    ok = o.optBoolean("ok"),
                    message = o.nullableString("message"),
                    status = o.nullableString("status"),
                    addressId = o.optString("addressId"),
                    galaxusOrderId = o.optString("galaxusOrderId"),
                    city = o.optString("city"),
                    zip = o.optString("zip"),
                    date = o.nullableString("date"),
                    items = o.optInt("items"),
                )
            },
            dryRun = json.optBoolean("dryRun"),
        )
    }

    /** Answer of POST /mail/cancel. */
    fun parseMailCancel(body: String): MailStatus = parseMail(JSONObject(body).optJSONObject("mail"))

    // Optional everywhere: older G-Track Desktop versions don't send emails.
    private fun parseMailState(o: JSONObject?) =
        if (o == null) MailState() else MailState(o.optBoolean("enabled"), o.optBoolean("testMode"))

    private fun parseMail(o: JSONObject?) = if (o == null) MailStatus() else MailStatus(
        status = o.optString("status", "none"),
        sendAt = o.nullableString("sendAt"),
        sentAt = o.nullableString("sentAt"),
        reason = o.nullableString("reason"),
    )

    // On Android, optString turns a JSON null into the text "null".
    private fun JSONObject.nullableString(key: String): String? = if (isNull(key)) null else optString(key)

    fun errorMessage(body: String): String? =
        runCatching { JSONObject(body).optString("message") }.getOrNull()?.ifBlank { null }

    private fun parseOrder(o: JSONObject) = OrderSummary(
        orderNumber = o.getString("orderNumber"),
        addressId = o.optString("addressId"),
        firstName = o.optString("firstName"),
        lastName = o.optString("lastName"),
        zip = o.optString("zip"),
        // isNull check first: on Android, optString turns a JSON null into the text "null".
        date = if (o.isNull("date")) null else o.getString("date"),
        shipping = o.optString("shipping"),
        trackingNumbers = o.getJSONArray("trackingNumbers").toStrings(),
        // Optional: older G-Track Desktop versions don't send it.
        locations = o.optJSONArray("locations")?.toStrings().orEmpty(),
        documentType = o.optString("documentType"),
        mail = o.optJSONObject("mail")?.let { OrderMail(it.optBoolean("possible"), it.nullableString("reason")) },
    )

    private fun JSONArray.toStrings(): List<String> = List(length()) { getString(it) }

}