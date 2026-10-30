package com.softwaare.trackingnumber.delivery

import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.settings.AppSettings

sealed interface DeliveryResult {
    data object Success : DeliveryResult
    data class Failure(val reason: String) : DeliveryResult
}

/**
 * A target a scanned tracking number can be handed to. Channels are tried in priority order by
 * [DeliveryCoordinator]; the first [DeliveryResult.Success] wins. New targets (e.g. the SQL Anywhere
 * import) are added by implementing this interface and registering it in AppContainer.
 */
interface DeliveryChannel {
    /** Stable id persisted in [ScanEntity.deliveredVia]. */
    val id: String
    val displayName: String

    /** Whether the user enabled and filled in everything this channel needs. */
    fun isConfigured(settings: AppSettings): Boolean

    /** Must not throw; network/IO problems are reported as [DeliveryResult.Failure]. */
    suspend fun deliver(scan: ScanEntity, settings: AppSettings): DeliveryResult
}
