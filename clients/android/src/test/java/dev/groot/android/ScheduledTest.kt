package dev.groot.android

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ScheduledTest {
    private fun task(sent: String) = ScheduledTask(JSONObject(sent))

    @Test
    fun `when it is done next, and how it repeats`() {
        // Act
        val once = task("""{"next": "Mon 04 Jan 2038 08:00", "repeats": null}""")
        val weekly = task("""{"next": "Mon 04 Jan 2038 08:00", "repeats": "every weekday at 08:00", "until": "2038-01-30"}""")

        // Assert
        assertEquals("Mon 4 Jan 2038, 08:00", once.at)
        assertFalse(once.repeats)
        assertEquals("Mon 4 Jan 2038, 08:00  ·  Every weekday at 08:00, until 30 Jan 2038", weekly.at)
        assertTrue(weekly.repeats)
    }

    @Test
    fun `one that is paused or being done says that in place of a time`() {
        // Act
        val paused = task("""{"next": "Mon 04 Jan 2038 08:00", "paused": true, "repeats": "every day at 08:00"}""").at
        val running = task("""{"next": null, "running": true}""").at

        // Assert
        assertEquals("Paused  ·  Every day at 08:00", paused)
        assertEquals("Doing it now", running)
    }

    @Test
    fun `how it went last time is said once there was one`() {
        // Act
        val failed = task("""{"last": "failed", "last_at": "2026-01-02T08:00:00"}""")
        val never = task("""{"last": "", "last_at": null}""")

        // Assert
        assertEquals("Last time: it didn't work  ·  Fri 2 Jan 2026, 08:00", failed.story)
        assertTrue(failed.wentWrong)
        assertNull(never.story)
    }
}
