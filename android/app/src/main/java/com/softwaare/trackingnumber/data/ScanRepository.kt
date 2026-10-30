package com.softwaare.trackingnumber.data

import com.softwaare.trackingnumber.scan.ParsedTrackingNumber
import kotlinx.coroutines.flow.Flow

class ScanRepository(private val dao: ScanDao) {

    fun observeAll(): Flow<List<ScanEntity>> = dao.observeAll()

    suspend fun pending(): List<ScanEntity> = dao.byStatus(DeliveryStatus.PENDING)

    suspend fun latestFor(trackingNumber: String): ScanEntity? = dao.latestFor(trackingNumber)

    /** @param assignment set when the number was already written into an order. */
    suspend fun add(parsed: ParsedTrackingNumber, barcodeFormat: String, assignment: Assignment? = null): Long {
        val now = System.currentTimeMillis()
        return dao.insert(
            ScanEntity(
                trackingNumber = parsed.trackingNumber,
                rawValue = parsed.rawValue,
                barcodeFormat = barcodeFormat,
                carrier = parsed.carrier.name,
                scannedAt = now,
                assignedOrder = assignment?.orderNumber,
                assignedAddressId = assignment?.addressId,
                assignedCustomer = assignment?.customer,
                assignedAt = assignment?.let { now },
            )
        )
    }

    /** Records (or with null clears) the order a scan was written into. */
    suspend fun setAssignment(scanId: Long, assignment: Assignment?) =
        dao.setAssignment(
            scanId, assignment?.orderNumber, assignment?.addressId, assignment?.customer,
            assignment?.let { System.currentTimeMillis() },
        )

    suspend fun markDelivered(scan: ScanEntity, channelId: String) =
        dao.markDelivered(scan.id, channelId, System.currentTimeMillis(), DeliveryStatus.DELIVERED)

    /** Records a failed attempt; the scan stays in the outbox unless [giveUp] is set. */
    suspend fun markAttemptFailed(scan: ScanEntity, error: String, giveUp: Boolean) =
        dao.markAttemptFailed(scan.id, if (giveUp) DeliveryStatus.FAILED else DeliveryStatus.PENDING, error)

    /** Annotates a pending scan without counting it as a delivery attempt. */
    suspend fun noteWaiting(scan: ScanEntity, reason: String) = dao.setLastError(scan.id, reason)

    /** Puts a scan back into the outbox (manual "send again" from the history screen). */
    suspend fun requeue(scan: ScanEntity) = dao.requeue(scan.id, DeliveryStatus.PENDING)

    suspend fun delete(scan: ScanEntity) = dao.delete(scan.id)
}
