package com.softwaare.trackingnumber.data

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.Query
import kotlinx.coroutines.flow.Flow

/**
 * Updates change only the columns they are about. A full-row update from a stale copy (e.g. the
 * delivery worker's) would otherwise wipe an assignment written in the meantime.
 */
@Dao
interface ScanDao {
    @Insert
    suspend fun insert(scan: ScanEntity): Long

    @Query("SELECT * FROM scans ORDER BY scannedAt DESC")
    fun observeAll(): Flow<List<ScanEntity>>

    @Query("SELECT * FROM scans WHERE status = :status ORDER BY scannedAt")
    suspend fun byStatus(status: DeliveryStatus): List<ScanEntity>

    @Query("SELECT * FROM scans WHERE trackingNumber = :trackingNumber ORDER BY scannedAt DESC LIMIT 1")
    suspend fun latestFor(trackingNumber: String): ScanEntity?

    @Query(
        "UPDATE scans SET status = :status, deliveredVia = :via, deliveredAt = :at, " +
            "attempts = attempts + 1, lastError = NULL WHERE id = :id"
    )
    suspend fun markDelivered(id: Long, via: String, at: Long, status: DeliveryStatus)

    @Query("UPDATE scans SET status = :status, attempts = attempts + 1, lastError = :error WHERE id = :id")
    suspend fun markAttemptFailed(id: Long, status: DeliveryStatus, error: String)

    @Query("UPDATE scans SET lastError = :reason WHERE id = :id")
    suspend fun setLastError(id: Long, reason: String?)

    @Query("UPDATE scans SET status = :status, attempts = 0, lastError = NULL WHERE id = :id")
    suspend fun requeue(id: Long, status: DeliveryStatus)

    @Query(
        "UPDATE scans SET assignedOrder = :order, assignedAddressId = :addressId, " +
            "assignedCustomer = :customer, assignedAt = :at WHERE id = :id"
    )
    suspend fun setAssignment(id: Long, order: String?, addressId: String?, customer: String?, at: Long?)

    @Query("DELETE FROM scans WHERE id = :id")
    suspend fun delete(id: Long)
}
