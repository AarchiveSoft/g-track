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
            CheckResult(r.getString("orderNumber"), r.getString("trackingNumber"), r.getString("status"))
        }
    }

    fun parseOutcome(body: String): AssignOutcome {
        val json = JSONObject(body)
        return AssignOutcome(json.getString("status"),
            json.getJSONArray("trackingNumbers").toStrings(),
            json.optBoolean("dryRun"))
    }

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
    )

    private fun JSONArray.toStrings(): List<String> = List(length()) { getString(it) }

}