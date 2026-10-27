package com.softwaare.trackingnumber.data

import androidx.room.Dao
import androidx.room.Insert
import androidx.room.Query
import androidx.room.Update
import kotlinx.coroutines.flow.Flow

@Dao
interface ScanDao {
    @Insert
    suspend fun insert(scan: ScanEntity): Long

    @Update
    suspend fun update(scan: ScanEntity)

    @Query("SELECT * FROM scans ORDER BY scannedAt DESC")
    fun observeAll(): Flow<List<ScanEntity>>

    @Query("SELECT * FROM scans WHERE status = :status ORDER BY scannedAt")
    suspend fun byStatus(status: DeliveryStatus): List<ScanEntity>

    @Query("SELECT * FROM scans WHERE trackingNumber = :trackingNumber ORDER BY scannedAt DESC LIMIT 1")
    suspend fun latestFor(trackingNumber: String): ScanEntity?

    @Query("DELETE FROM scans WHERE id = :id")
    suspend fun delete(id: Long)
}
