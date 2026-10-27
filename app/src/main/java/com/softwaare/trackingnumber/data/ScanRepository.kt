package com.softwaare.trackingnumber.data

import com.softwaare.trackingnumber.scan.ParsedTrackingNumber
import kotlinx.coroutines.flow.Flow

class ScanRepository(private val dao: ScanDao) {

    fun observeAll(): Flow<List<ScanEntity>> = dao.observeAll()

    suspend fun pending(): List<ScanEntity> = dao.byStatus(DeliveryStatus.PENDING)

    suspend fun latestFor(trackingNumber: String): ScanEntity? = dao.latestFor(trackingNumber)

    suspend fun add(parsed: ParsedTrackingNumber, barcodeFormat: String): Long =
        dao.insert(
            ScanEntity(
                trackingNumber = parsed.trackingNumber,
                rawValue = parsed.rawValue,
                barcodeFormat = barcodeFormat,
                carrier = parsed.carrier.name,
                scannedAt = System.currentTimeMillis(),
            )
        )

    suspend fun markDelivered(scan: ScanEntity, channelId: String) =
        dao.update(
            scan.copy(
                status = DeliveryStatus.DELIVERED,
                deliveredVia = channelId,
                deliveredAt = System.currentTimeMillis(),
                attempts = scan.attempts + 1,
                lastError = null,
            )
        )

    /** Records a failed attempt; the scan stays in the outbox unless [giveUp] is set. */
    suspend fun markAttemptFailed(scan: ScanEntity, error: String, giveUp: Boolean) =
        dao.update(
            scan.copy(
                status = if (giveUp) DeliveryStatus.FAILED else DeliveryStatus.PENDING,
                attempts = scan.attempts + 1,
                lastError = error,
            )
        )

    /** Annotates a pending scan without counting it as a delivery attempt. */
    suspend fun noteWaiting(scan: ScanEntity, reason: String) =
        dao.update(scan.copy(lastError = reason))

    /** Puts a scan back into the outbox (manual "send again" from the history screen). */
    suspend fun requeue(scan: ScanEntity) =
        dao.update(scan.copy(status = DeliveryStatus.PENDING, attempts = 0, lastError = null))

    suspend fun delete(scan: ScanEntity) = dao.delete(scan.id)
}
