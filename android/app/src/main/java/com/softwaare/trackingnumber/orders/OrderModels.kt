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
    /** Would the scanned number get a customer email for this order? Null: server sends no emails. */
    val mail: OrderMail? = null,
) {
    val isDeliveryNote: Boolean get() = documentType == "delivery_note"

    val displayName: String get() = "$firstName $lastName".trim()
}

/**
 * The server's answer for one order of the list: [possible] = an email would be sent. Otherwise
 * [reason]: no_email (the customer has no address), dpd_comfort, dpd_not_classic, unknown_carrier.
 */
data class OrderMail(val possible: Boolean, val reason: String? = null) {
    val noEmail: Boolean get() = reason == "no_email"
}

/** A stock location a personal phone can switch the list to (e.g. "2" / "Zürich"). */
data class LocationOption(val id: String, val name: String)

/** Does the server send customer emails with the tracking link? (From /orders and /ping.) */
data class MailState(val enabled: Boolean = false, val testMode: Boolean = false)

/**
 * The customer email of one tracking number. status: none, pending (waiting for [sendAt], can be
 * cancelled), sent, cancelled, skipped ([reason]: no_email, dpd_comfort, dpd_not_classic, ...), failed.
 * Times are local ISO timestamps ("2026-11-02T17:00:00").
 */
data class MailStatus(
    val status: String = "none",
    val sendAt: String? = null,
    val sentAt: String? = null,
    val reason: String? = null,
) {
    val isPending: Boolean get() = status == "pending"
}

/** One answer of GET /orders: the orders, plus where a personal phone could switch to. */
data class OrderPage(
    val orders: List<OrderSummary>,
    val availableLocations: List<LocationOption>,
    val mail: MailState = MailState(),
    /** Galaxus parcels for this person: "always", "optional" (switch in Settings) or "" (not shown). */
    val galaxus: String = "",
)

/**
 * One typed order number of a Galaxus parcel, as the server checked it. [ok] false: [message] says
 * why (German, from the server). [status] "already": the number is in the order already.
 */
data class ParcelOrder(
    val orderNumber: String,
    val ok: Boolean,
    val message: String? = null,
    val status: String? = null,
    val addressId: String = "",
    val galaxusOrderId: String = "",
    val city: String = "",
    val zip: String = "",
    val date: String? = null,
    val items: Int = 0,
)

/** Answer of POST /galaxus/check and /galaxus/assign. */
data class ParcelResult(
    val orders: List<ParcelOrder>,
    val dryRun: Boolean = false,
)

/** Answer of POST /check: is the number still in the order? status = present, missing or unknown. */
data class CheckResult(
    val orderNumber: String,
    val trackingNumber: String,
    val status: String,
    val mail: MailStatus = MailStatus(),
) {
    val isMissing: Boolean get() = status == "missing"
}

data class AssignOutcome(
    val status: String,
    val trackingNumbers: List<String>,
    val dryRun: Boolean,
    val mail: MailStatus = MailStatus(),
)

sealed interface OrderResult<out T> {
    data class Ok<T>(val value: T) : OrderResult<T>
    data class Error(val message: UiText) : OrderResult<Nothing>
}