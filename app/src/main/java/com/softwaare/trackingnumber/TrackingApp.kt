package com.softwaare.trackingnumber

import android.app.Application
import android.content.Context
import androidx.room.Room
import com.softwaare.trackingnumber.data.AppDatabase
import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.delivery.DeliveryCoordinator
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import com.softwaare.trackingnumber.delivery.DesktopReceiverChannel
import com.softwaare.trackingnumber.delivery.EmailChannel
import com.softwaare.trackingnumber.delivery.SqlAnywhereChannel
import com.softwaare.trackingnumber.settings.SettingsRepository
import okhttp3.OkHttpClient
import java.util.concurrent.TimeUnit

class TrackingApp : Application() {
    lateinit var container: AppContainer
        private set

    override fun onCreate() {
        super.onCreate()
        container = AppContainer(this)
        // Pick up anything left in the outbox from a previous session.
        container.deliveryScheduler.enqueue()
    }
}

/** Manual dependency wiring; small enough that a DI framework isn't worth it yet. */
class AppContainer(context: Context) {

    private val database = Room.databaseBuilder(context, AppDatabase::class.java, "tracking.db").build()

    // Short timeouts so an offline desktop falls through to email quickly.
    private val httpClient = OkHttpClient.Builder()
        .connectTimeout(3, TimeUnit.SECONDS)
        .readTimeout(5, TimeUnit.SECONDS)
        .callTimeout(10, TimeUnit.SECONDS)
        .build()

    val scanRepository = ScanRepository(database.scanDao())
    val settingsRepository = SettingsRepository(context)
    val desktopChannel = DesktopReceiverChannel(httpClient)
    val emailChannel = EmailChannel()
    val deliveryScheduler = DeliveryScheduler(context)

    /** Priority order: first configured channel that succeeds wins. */
    val deliveryCoordinator = DeliveryCoordinator(
        scans = scanRepository,
        settingsRepository = settingsRepository,
        channels = listOf(SqlAnywhereChannel(), desktopChannel, emailChannel),
    )
}
