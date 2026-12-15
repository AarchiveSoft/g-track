package com.softwaare.trackingnumber.ui.scan

import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioTrack
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.remember
import kotlin.math.PI
import kotlin.math.exp
import kotlin.math.sin

/**
 * The "got it" sound after a scan: a soft marimba-like "du-dum" (E5 then A5, about 0.45 s),
 * generated here rather than one of Android's plain beeps. Plays at the notification volume, like
 * the beep before it. Sound is optional: if the audio track can't be created, nothing plays.
 */
class ScanSound {

    private val track: AudioTrack? = runCatching {
        val pcm = chime()
        AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_NOTIFICATION)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
                    .build(),
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(SAMPLE_RATE)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build(),
            )
            .setTransferMode(AudioTrack.MODE_STATIC)
            .setBufferSizeInBytes(pcm.size * 2)
            .build()
            .also { it.write(pcm, 0, pcm.size) }
    }.getOrNull()

    fun play() {
        val t = track ?: return
        runCatching {
            t.stop()
            t.reloadStaticData()
            t.play()
        }
    }

    fun release() {
        track?.release()
    }

    private fun chime(): ShortArray {
        val total = (SAMPLE_RATE * 0.46).toInt()
        val out = DoubleArray(total)
        // Two clearly separate notes with a short pause, so the ear hears "du-dum", not a slide.
        note(out, start = 0.0, frequency = 659.3, decay = 0.06, length = 0.12) // E5
        note(out, start = 0.14, frequency = 880.0, decay = 0.12, length = 0.30) // A5
        val peak = out.maxOf { kotlin.math.abs(it) }.takeIf { it > 0 } ?: 1.0
        return ShortArray(total) { (out[it] / peak * Short.MAX_VALUE * VOLUME).toInt().toShort() }
    }

    private fun note(out: DoubleArray, start: Double, frequency: Double, decay: Double, length: Double) {
        val first = (start * SAMPLE_RATE).toInt()
        val count = (length * SAMPLE_RATE).toInt()
        for (i in 0 until count) {
            val index = first + i
            if (index >= out.size) break
            val t = i.toDouble() / SAMPLE_RATE
            val attack = (t / ATTACK).coerceAtMost(1.0) // no click at the start
            val envelope = attack * exp(-t / decay)
            // Marimba-like: warm fundamental, a "strike" overtone that dies within ~15 ms, a little octave.
            val wave = sin(2 * PI * frequency * t) +
                0.35 * exp(-t / STRIKE) * sin(2 * PI * 4 * frequency * t) +
                0.1 * sin(2 * PI * 2 * frequency * t)
            out[index] += envelope * wave
        }
    }

    private companion object {
        const val SAMPLE_RATE = 44_100
        const val ATTACK = 0.003
        const val STRIKE = 0.015
        const val VOLUME = 0.7
    }
}

@Composable
fun rememberScanSound(): ScanSound {
    val sound = remember { ScanSound() }
    DisposableEffect(sound) { onDispose { sound.release() } }
    return sound
}
