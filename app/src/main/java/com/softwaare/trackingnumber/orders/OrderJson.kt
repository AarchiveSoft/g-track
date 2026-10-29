package com.softwaare.trackingnumber.orders

import org.json.JSONArray
import org.json.JSONObject

object OrderJson {
    fun parseOrders(body: String): List<OrderSummary> {
        val array = JSONObject(body).getJSONArray("orders")
        return List(array.length()) { i -> parseOrder(array.getJSONObject(i))}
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
        invoiceDate = if (o.isNull("invoiceDate")) null else o.getString("invoiceDate"),
        shipping = o.optString("shipping"),
        trackingNumbers = o.getJSONArray("trackingNumbers").toStrings(),
    )

    private fun JSONArray.toStrings(): List<String> = List(length()) { getString(it) }

}