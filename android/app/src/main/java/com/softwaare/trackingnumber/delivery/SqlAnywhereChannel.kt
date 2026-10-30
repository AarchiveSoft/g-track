package com.softwaare.trackingnumber.delivery

import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.settings.AppSettings

/**
 * Placeholder for the final target: importing scans into the SQL Anywhere 16 database.
 * Disabled until the integration route is decided. Candidate routes (details in README.md):
 *
 *  1. SQL Anywhere's built-in HTTP web services (`CREATE SERVICE ...`, server started with `-xs http`):
 *     the phone POSTs to the database server directly, which calls a stored procedure.
 *     No middleware; implementation here would look much like [DesktopReceiverChannel].
 *  2. Via the desktop receiver / a small server-side service that inserts through ODBC
 *     (`Driver={SQL Anywhere 16}`). The phone side then needs no change at all.
 *  3. Direct JDBC from Android: not recommended. The SQL Anywhere JDBC driver needs native
 *     libraries, and exposing the DB port to phones is a security risk.
 *
 * Whatever route is chosen, send [ScanEntity.uuid] along and make the insert idempotent on it,
 * because the outbox retries until it gets a success.
 */
class SqlAnywhereChannel : DeliveryChannel {

    override val id = "sqlanywhere"
    override val displayName = "SQL Anywhere"

    override fun isConfigured(settings: AppSettings) = false

    override suspend fun deliver(scan: ScanEntity, settings: AppSettings): DeliveryResult =
        DeliveryResult.Failure("SQL Anywhere import is not implemented yet")
}
