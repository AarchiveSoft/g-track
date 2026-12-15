package com.softwaare.trackingnumber.ui.scan

import android.media.AudioManager
import android.media.ToneGenerator
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.FlashlightOff
import androidx.compose.material.icons.filled.FlashlightOn
import androidx.compose.material3.Button
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import com.softwaare.trackingnumber.R
import com.softwaare.trackingnumber.scan.DocumentTextAnalyzer

/**
 * Full-screen camera for a Galaxus parcel: reads the order number off each delivery note or
 * invoice held in view and adds it with a beep, one document after the other. A number counts once
 * it was read the same in two frames in a row, so a half-read number isn't taken.
 *
 * @param known numbers already in the parcel (not added again, no message)
 * @param onNumber adds a number; false if it wasn't added
 */
@Composable
fun DocumentScannerDialog(known: Set<String>, onNumber: (String) -> Boolean, onDone: () -> Unit) {
    val currentKnown by rememberUpdatedState(known)
    val currentOnNumber by rememberUpdatedState(onNumber)
    val haptics = LocalHapticFeedback.current
    val tone = remember { runCatching { ToneGenerator(AudioManager.STREAM_NOTIFICATION, 80) }.getOrNull() }
    DisposableEffect(Unit) { onDispose { tone?.release() } }

    val added = remember { mutableStateListOf<String>() }
    var torchOn by remember { mutableStateOf(false) }
    val analyzer = remember {
        var previous: String? = null
        DocumentTextAnalyzer { number ->
            if (number != null && number == previous && number !in currentKnown && number !in added) {
                if (currentOnNumber(number)) {
                    added += number
                    tone?.startTone(ToneGenerator.TONE_PROP_BEEP, 150)
                    haptics.performHapticFeedback(HapticFeedbackType.LongPress)
                }
            }
            previous = number
        }
    }

    Dialog(onDismissRequest = onDone, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Box(Modifier.fillMaxSize().background(Color.Black)) {
            CameraPreview(analyzer, torchOn, onRelease = analyzer::close)
            Column(
                Modifier.fillMaxSize().safeDrawingPadding().padding(16.dp),
                verticalArrangement = Arrangement.SpaceBetween,
            ) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        stringResource(R.string.doc_scan_hint),
                        color = Color.White,
                        style = MaterialTheme.typography.bodyLarge,
                        modifier = Modifier
                            .weight(1f)
                            .background(Color.Black.copy(alpha = 0.55f), MaterialTheme.shapes.medium)
                            .padding(12.dp),
                    )
                    FilledTonalIconButton(onClick = { torchOn = !torchOn }, modifier = Modifier.padding(start = 8.dp)) {
                        Icon(if (torchOn) Icons.Filled.FlashlightOff else Icons.Filled.FlashlightOn, contentDescription = null)
                    }
                }
                Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                    if (added.isNotEmpty()) {
                        Text(
                            stringResource(R.string.doc_scan_added, added.joinToString(", ")),
                            color = Color.White,
                            textAlign = TextAlign.Center,
                            style = MaterialTheme.typography.titleMedium,
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(Color.Black.copy(alpha = 0.55f), MaterialTheme.shapes.medium)
                                .padding(12.dp),
                        )
                    }
                    Button(onClick = onDone, modifier = Modifier.fillMaxWidth().padding(top = 12.dp)) {
                        Text(stringResource(R.string.doc_scan_done))
                    }
                }
            }
        }
    }
}
