package com.softwaare.trackingnumber.ui

import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

private val timestampFormat: DateTimeFormatter =
    DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT).withZone(ZoneId.systemDefault())

fun formatTimestamp(epochMillis: Long): String = timestampFormat.format(Instant.ofEpochMilli(epochMillis))
