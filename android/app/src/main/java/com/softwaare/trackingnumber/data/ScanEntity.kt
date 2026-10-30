package com.softwaare.trackingnumber.data

import androidx.room.Entity
import androidx.room.Index
import androidx.room.PrimaryKey
import androidx.room.TypeConverter
import java.util.UUID

enum class DeliveryStatus { PENDING, DELIVERED, FAILED }

/**
 * One scanned tracking number. The phone keeps every scan locally so nothing is lost while the
 * desktop/database targets are unreachable; [DeliveryStatus.PENDING] rows are the outbox.
 */
@Entity(
    tableName = "scans",
    indices = [Index("trackingNumber"), Index("status"), Index(value = ["uuid"], unique = true)],
)
data class ScanEntity(
    @PrimaryKey(autoGenerate = true) val id: Long = 0,
    /** Stable id sent with every delivery so receivers (and later the SQL Anywhere import) can de-duplicate retries. */
    val uuid: String = UUID.randomUUID().toString(),
    val trackingNumber: String,
    val rawValue: String,
    val barcodeFormat: String,
    val carrier: String,
    val scannedAt: Long,
    val status: DeliveryStatus = DeliveryStatus.PENDING,
    /** [com.softwaare.trackingnumber.delivery.DeliveryChannel.id] that accepted the scan. */
    val deliveredVia: String? = null,
    val deliveredAt: Long? = null,
    val attempts: Int = 0,
    val lastError: String? = null,
    /** Order the number was written into (via G-Track Desktop); null = not assigned (yet). */
    val assignedOrder: String? = null,
    /** Customer id of that order; the server checks it again on undo. */
    val assignedAddressId: String? = null,
    /** Customer name at assignment time, for the history list. */
    val assignedCustomer: String? = null,
    val assignedAt: Long? = null,
)

/** Which order a scan was assigned to. */
data class Assignment(val orderNumber: String, val addressId: String, val customer: String)

class Converters {
    @TypeConverter
    fun statusToString(status: DeliveryStatus): String = status.name

    @TypeConverter
    fun stringToStatus(value: String): DeliveryStatus = DeliveryStatus.valueOf(value)
}
