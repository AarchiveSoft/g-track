package com.softwaare.trackingnumber.ui.theme

import android.os.Build
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.dynamicDarkColorScheme
import androidx.compose.material3.dynamicLightColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext

/** GraphicArt's company colour (#006B8D) and a lighter tone of it that reads on dark backgrounds. */
private val Brand = Color(0xFF006B8D)
private val BrandOnDark = Color(0xFF7DD0F0)
private val OnBrandOnDark = Color(0xFF003547)

@Composable
fun TrackingTheme(content: @Composable () -> Unit) {
    val dark = isSystemInDarkTheme()
    // Android 12+ tints the neutral tones from the wallpaper; the accent (buttons, progress, ticks)
    // is always the company colour, so the app looks the same on every phone.
    val base = when {
        Build.VERSION.SDK_INT >= Build.VERSION_CODES.S -> {
            val context = LocalContext.current
            if (dark) dynamicDarkColorScheme(context) else dynamicLightColorScheme(context)
        }
        dark -> darkColorScheme()
        else -> lightColorScheme()
    }
    val colorScheme = if (dark) {
        base.copy(primary = BrandOnDark, onPrimary = OnBrandOnDark)
    } else {
        base.copy(primary = Brand, onPrimary = Color.White)
    }
    MaterialTheme(colorScheme = colorScheme, content = content)
}
