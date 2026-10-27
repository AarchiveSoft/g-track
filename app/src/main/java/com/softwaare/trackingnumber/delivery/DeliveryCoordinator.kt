package com.softwaare.trackingnumber.delivery

import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.settings.SettingsRepository

/**
 * Works through the outbox: every pending scan is offered to the configured channels in priority
 * order (database → desktop → email) until one accepts it.
 */
class DeliveryCoordinator(
    private val scans: ScanRepository,
    private val settingsRepository: SettingsRepository,
    private val channels: List<DeliveryChannel>,
) {

    /** @return true when nothing is left that is worth retrying later. */
    suspend fun deliverPending(): Boolean {
        val settings = settingsRepository.current()
        val active = channels.filter { it.isConfigured(settings) }
        var retryLater = false

        for (scan in scans.pending()) {
            if (active.isEmpty()) {
                // Stays in the outbox; saving the settings triggers another delivery run.
                scans.noteWaiting(scan, "No delivery target configured – check Settings")
                continue
            }

            val errors = mutableListOf<String>()
            var delivered = false
            for (channel in active) {
                when (val result = channel.deliver(scan, settings)) {
                    DeliveryResult.Success -> {
                        scans.markDelivered(scan, channel.id)
                        delivered = true
                        break
                    }
                    is DeliveryResult.Failure -> errors += result.reason
                }
            }

            if (!delivered) {
                val giveUp = scan.attempts + 1 >= MAX_ATTEMPTS
                scans.markAttemptFailed(scan, errors.joinToString("\n"), giveUp)
                if (!giveUp) retryLater = true
            }
        }
        return !retryLater
    }

    companion object {
        /** With WorkManager's exponential backoff starting at 30 s this covers roughly two hours. */
        const val MAX_ATTEMPTS = 8
    }
}
