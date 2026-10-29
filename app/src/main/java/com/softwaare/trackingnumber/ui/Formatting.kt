package com.softwaare.trackingnumber.ui

import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

private val timestampFormat: DateTimeFormatter =
    DateTimeFormatter.ofLocalizedDateTime(FormatStyle.SHORT).withZone(ZoneId.systemDefault())

fun formatTimestamp(epochMillis: Long): String = timestampFormat.format(Instant.ofEpochMilli(epochMillis))

private val dateFormat: DateTimeFormatter = DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM)

/** "2026-10-23" from the server → "23.10.2026" (German) / "Oct 23, 2026" (English); unparsable input as is. */
fun formatIsoDate(isoDate: String): String =
    runCatching { dateFormat.format(LocalDate.parse(isoDate)) }.getOrDefault(isoDate)
