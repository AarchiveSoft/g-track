package com.softwaare.trackingnumber.data

import androidx.room.AutoMigration
import androidx.room.Database
import androidx.room.RoomDatabase
import androidx.room.TypeConverters

/**
 * Version history:
 *  1 – scans with delivery status
 *  2 – assigned order per scan (assignedOrder, assignedAddressId, assignedCustomer, assignedAt)
 *
 * AutoMigration lets Room generate the upgrade SQL by comparing the exported schemas in
 * app/schemas (keep those files in git). Phones with version 1 keep all their scans.
 */
@Database(
    entities = [ScanEntity::class],
    version = 2,
    exportSchema = true,
    autoMigrations = [AutoMigration(from = 1, to = 2)],
)
@TypeConverters(Converters::class)
abstract class AppDatabase : RoomDatabase() {
    abstract fun scanDao(): ScanDao
}
