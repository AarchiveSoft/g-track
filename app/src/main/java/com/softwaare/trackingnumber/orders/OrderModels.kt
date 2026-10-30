package com.softwaare.trackingnumber.orders

import com.softwaare.trackingnumber.ui.UiText

data class OrderSummary(
    val orderNumber: String,
    val addressId: String,
    val firstName: String,
    val lastName: String,
    val zip: String,
    /** Invoice or delivery-note date ("2026-10-29"); see [documentType]. */
    val date: String?,
    val shipping: String,
    val trackingNumbers: List<String>,
    /** Stock locations of the order's items, e.g. ["Bern", "Zürich"] for a mixed order. */
    val locations: List<String> = emptyList(),
    /** "invoice" or "delivery_note" ("" if unknown). */
    val documentType: String = "",
) {
    val isDeliveryNote: Boolean get() = documentType == "delivery_note"

    val displayName: String get() = "$firstName $lastName".trim()
}

/** A stock location a personal phone can switch the list to (e.g. "2" / "Zürich"). */
data class LocationOption(val id: String, val name: String)

/** One answer of GET /orders: the orders, plus where a personal phone could switch to. */
data class OrderPage(val orders: List<OrderSummary>, val availableLocations: List<LocationOption>)

/** Answer of POST /check: is the number still in the order? status = present, missing or unknown. */
data class CheckResult(val orderNumber: String, val trackingNumber: String, val status: String) {
    val isMissing: Boolean get() = status == "missing"
}

data class AssignOutcome(val status: String, val trackingNumbers: List<String>, val dryRun: Boolean)

sealed interface OrderResult<out T> {
    data class Ok<T>(val value: T) : OrderResult<T>
    data class Error(val message: UiText) : OrderResult<Nothing>
}