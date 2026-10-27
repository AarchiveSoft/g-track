package com.softwaare.trackingnumber.ui.history

import androidx.lifecycle.ViewModel
import androidx.lifecycle.ViewModelProvider.AndroidViewModelFactory.Companion.APPLICATION_KEY
import androidx.lifecycle.viewModelScope
import androidx.lifecycle.viewmodel.initializer
import androidx.lifecycle.viewmodel.viewModelFactory
import com.softwaare.trackingnumber.TrackingApp
import com.softwaare.trackingnumber.data.ScanEntity
import com.softwaare.trackingnumber.data.ScanRepository
import com.softwaare.trackingnumber.delivery.DeliveryScheduler
import kotlinx.coroutines.flow.SharingStarted
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.stateIn
import kotlinx.coroutines.launch

class HistoryViewModel(
    private val scans: ScanRepository,
    private val scheduler: DeliveryScheduler,
) : ViewModel() {

    val items: StateFlow<List<ScanEntity>> =
        scans.observeAll().stateIn(viewModelScope, SharingStarted.WhileSubscribed(5_000), emptyList())

    fun sendAgain(scan: ScanEntity) {
        viewModelScope.launch {
            scans.requeue(scan)
            scheduler.enqueue()
        }
    }

    fun delete(scan: ScanEntity) {
        viewModelScope.launch { scans.delete(scan) }
    }

    companion object {
        val Factory = viewModelFactory {
            initializer {
                val container = (this[APPLICATION_KEY] as TrackingApp).container
                HistoryViewModel(container.scanRepository, container.deliveryScheduler)
            }
        }
    }
}
