package com.softwaare.trackingnumber.orders

import com.softwaare.trackingnumber.ui.UiText

data class OrderSummary(
    val orderNumber: String,
    val addressId: String,
    val firstName: String,
    val lastName: String,
    val zip: String,
    val invoiceDate: String?,
    val shipping: String,
    val trackingNumbers: List<String>,
) {
    val displayName: String get() = "$firstName $lastName".trim()
}

data class AssignOutcome(val status: String, val trackingNumbers: List<String>, val dryRun: Boolean)

sealed interface OrderResult<out T> {
    data class Ok<T>(val value: T) : OrderResult<T>
    data class Error(val message: UiText) : OrderResult<Nothing>
}