package dev.groot.android

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SkillsTest {
    private fun skill(more: String) = Skill(JSONObject(
        """{"id": "s1", "title": "Write a report", "when": "Each Friday", "how": "1. Ask", "on": true, "learned": true,
            "can_go_back": false, "made": "2026-01-05T09:00:00+05:30", "changed": null, $more}"""))

    @Test
    fun `a skill says where it came from and how often it was used`() {
        // Act
        val unused = skill(""""uses": 0, "last_used": null""")
        val used = skill(""""uses": 1, "last_used": "2026-01-05T09:00:00+05:30"""")

        // Assert
        assertEquals("Groot worked this out · not used yet", unused.summary)
        assertTrue(used.summary.startsWith("Groot worked this out · used once, last "))
        assertFalse("T" in used.summary)
    }

    @Test
    fun `only a draft waits for a yes, and says what it would change`() {
        // Act
        val kept = skill(""""uses": 0""")
        val new = skill(""""uses": 0, "changes": """"")
        val change = skill(""""uses": 0, "changes": "Report"""")

        // Assert
        assertEquals(listOf(false, true, true), listOf(kept, new, change).map { it.isDraft })
        assertEquals("New. Groot goes by it once you keep it.", new.asks)
        assertEquals("Changes “Report”, once you keep it.", change.asks)
    }

    @Test
    fun `what is typed travels on one line, as the service reads it`() {
        // Arrange
        val text = SkillText("Report", "On Friday", "1. Ask\n2. Write “it” down", "s1")

        // Act
        val line = text.line

        // Assert
        assertFalse("\n" in line)
        assertEquals("1. Ask\n2. Write “it” down", JSONObject(line).getString("how"))
        assertEquals("On Friday", JSONObject(line).getString("when"))
    }

    @Test
    fun `it can be saved only once all of it is there`() {
        // Act
        val whole = listOf(SkillText("a", "b", "c"), SkillText("a", "b", " \n"), SkillText()).map { it.isWhole }

        // Assert
        assertEquals(listOf(true, false, false), whole)
    }
}
