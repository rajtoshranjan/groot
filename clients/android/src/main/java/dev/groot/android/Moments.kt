// Times in words, as on the Mac (ListedMoment and ISODate in Groot.swift).
package dev.groot.android

import java.time.DateTimeException
import java.time.LocalDate
import java.time.LocalDateTime
import java.time.OffsetDateTime
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

object Moments {
    private val LISTED = DateTimeFormatter.ofPattern("EEE dd MMM yyyy HH:mm", Locale.ENGLISH)

    /** The date-times the service sends, and those in a proposal, which are local and carry
     * no offset. */
    fun parse(text: String): LocalDateTime? = attempt {
        OffsetDateTime.parse(text).atZoneSameInstant(ZoneId.systemDefault()).toLocalDateTime()
    } ?: attempt { LocalDateTime.parse(text) }

    /** "Tue 22 Dec 2026, 14:00". */
    fun words(at: LocalDateTime): String = write(at, "EEE d MMM yyyy, HH:mm")

    /** The same for one the service sends; null when it sends none. */
    fun words(sent: String?): String? = sent?.let { parse(it) }?.let { words(it) }

    /** The times in lists of Groot's own, "Fri 18 Dec 2026 18:00": "Today, 18:00" or
     * "Fri 18 Dec, 18:00", with the year only when it isn't this one. */
    fun listed(text: String, now: LocalDateTime = LocalDateTime.now()): String =
        attempt { LocalDateTime.parse(text, LISTED) }?.let { listed(it, now) } ?: text

    fun listed(at: LocalDateTime, now: LocalDateTime = LocalDateTime.now()): String {
        near(at.toLocalDate(), now.toLocalDate())?.let { return "$it, ${time(at)}" }
        return write(at, if (at.year == now.year) "EEE d MMM, HH:mm" else "EEE d MMM yyyy, HH:mm")
    }

    /** "Today", "Yesterday", or "Friday 18 Dec". */
    fun day(at: LocalDate, today: LocalDate = LocalDate.now()): String =
        near(at, today)?.takeIf { at <= today } ?: at.format(DateTimeFormatter.ofPattern("EEEE d MMM"))

    /** The time alone today, with the day before that. */
    fun moment(at: LocalDateTime, today: LocalDate = LocalDate.now()): String =
        if (at.toLocalDate() == today) time(at) else write(at, "d MMM, HH:mm")

    /** "30 Jan 2026", for a day as 2026-01-30. */
    fun date(text: String): String? = attempt { LocalDate.parse(text) }?.let(::date)

    fun date(at: LocalDate): String = at.format(DateTimeFormatter.ofPattern("d MMM yyyy"))

    /** How something repeats: "Every weekday at 11:00, until 30 Jan 2026". */
    fun rhythm(repeats: String?, until: String?): String? = repeats?.let { words ->
        val last = until?.let(::date)
        words.replaceFirstChar(Char::uppercase) + if (last == null) "" else ", until $last"
    }

    fun time(at: LocalDateTime): String = write(at, "HH:mm")

    private fun near(day: LocalDate, today: LocalDate): String? = when (day) {
        today -> "Today"
        today.minusDays(1) -> "Yesterday"
        today.plusDays(1) -> "Tomorrow"
        else -> null
    }

    private fun write(at: LocalDateTime, pattern: String): String = at.format(DateTimeFormatter.ofPattern(pattern))

    private fun <T> attempt(read: () -> T): T? = try {
        read()
    } catch (_: DateTimeException) {
        null
    }
}
