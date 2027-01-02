package dev.groot.android

import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ApprovalsTest {
    private fun rule(more: String) = ApprovalRule(
        JSONObject("""{"id": "r1", "title": "Send email", "created_at": "2027-01-02T09:00:00", $more}"""))

    @Test
    fun `a rule says what must stay the same, or that nothing must`() {
        // Act
        val limits = listOf("""{"to": "ariel@example.com", "cc": ""}""", "{}").map { rule(""""same": $it""").limits }

        // Assert
        assertEquals(
            listOf(listOf("Only when Cc is left out", "Only when To is “ariel@example.com”"), listOf("Whatever it is given")),
            limits)
    }

    @Test
    fun `a rule says since when it is there and how often it was used`() {
        // Act
        val unused = rule(""""same": {}, "last_used": null""").story
        val once = rule(""""used": 1, "last_used": "2026-03-04T18:00:00"""").story

        // Assert
        assertEquals("Allowed 2 Jan 2027  ·  Hasn't run yet", unused)
        assertEquals("Allowed 2 Jan 2027  ·  Ran once, last 4 Mar, 18:00", once)
    }

    @Test
    fun `an offer starts with what is best kept the same, and what has to be`() {
        // Arrange
        val offer = AlwaysOffer(JSONObject("""{"title": "Send email", "limits": [
            {"name": "to", "value": "ariel@example.com", "suggested": false, "fixed": true},
            {"name": "subject", "value": "Hi", "suggested": false, "fixed": false},
            {"name": "zone", "value": "", "suggested": true, "fixed": false}]}"""))

        // Act
        val suggested = offer.suggested

        // Assert
        assertEquals(setOf("to", "zone"), suggested)
        assertEquals("Zone is left out", offer.limits[2].words)
    }

    @Test
    fun `a yes for good names all that stays the same, or says that nothing does`() {
        // Act
        val some = AlwaysOffer.arguments(setOf("to", "cc"))
        val none = AlwaysOffer.arguments(emptySet())

        // Assert
        assertEquals(listOf("--always", "--same", "cc", "--same", "to"), some)
        assertEquals(listOf("--always", "--same", ""), none)
    }

    @Test
    fun `a tool to allow says what it does and what that means`() {
        // Act
        val tool = AllowableTool(JSONObject(
            """{"tool": "rules__send_email", "about": "Sends a mail.", "permission": "irreversible_write", "needs": ["to", "cc"]}"""))

        // Assert
        assertEquals("Sends a mail.\nChanges something outside Groot. It can't be undone.", tool.about)
        assertEquals(listOf("to", "cc"), tool.needs)
    }

    @Test
    fun `what Groot changed says whose yes it was`() {
        // Act
        val tags = listOf(
            """{"confirmed": true}""", """{"confirmed": true, "allowed": "asked"}""", """{"confirmed": true, "allowed": "rule"}""",
            """{"confirmed": true, "allowed": "rule", "failed": true}""", """{"allowed": null}""",
        ).map { HistoryEntry(JSONObject(it)).tag }

        // Assert
        assertEquals(listOf("You confirmed", "You asked for it", "Always allowed", "Failed", ""), tags)
    }

    @Test
    fun `only a write that may be allowed for good offers it`() {
        // Act
        val offered = listOf("""{"always": true}""", "{}").map { Proposal(JSONObject(it)).canAlways }

        // Assert
        assertEquals(listOf(true, false), offered)
        assertTrue("Approvals" in Section.known.map { it.title })
    }
}
