package dev.groot.android

import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SettingsTest {
    private fun setting(sent: String) = Setting(JSONObject(sent))

    @Test
    fun `a setting's name is spelled out without the group's own name`() {
        // Act
        val titles = listOf(
            """{"name": "google_client_id", "group": "Google"}""",
            """{"name": "holds_enabled", "group": "Holds"}""",
            """{"name": "journal_days", "group": "Privacy"}""",
        ).map { setting(it).title }

        // Assert
        assertEquals(listOf("Client ID", "Holds enabled", "Days past conversations are kept"), titles)
    }

    @Test
    fun `what a setting takes is one line, and a secret's usual value isn't in it`() {
        // Act
        val hints = listOf(
            """{"name": "a", "kind": "int", "range": "5 to 300", "default": 20, "value": 20}""",
            """{"name": "b", "kind": "secret", "default": "hush", "value": "", "examples": ["sk-…"]}""",
        ).map { setting(it).hint }

        // Assert
        assertEquals(listOf("Takes 5 to 300  ·  Default 20", "For example sk-…"), hints)
    }

    @Test
    fun `a provider's settings show while it answers or stands in, and not otherwise`() {
        // Arrange
        val catalog = Catalog(JSONObject("""{"providers": ["chatgpt", "openai"], "settings": [
            {"name": "chatgpt_model", "kind": "text", "provider": "chatgpt"},
            {"name": "openai_api_key", "kind": "secret", "provider": "openai"},
            {"name": "compat_model", "kind": "text", "provider": "openai_compatible"}]}"""))

        // Act
        val shown = catalog.settings.filter { it.isVisible(catalog) }.map { it.name }

        // Assert
        assertEquals(listOf("chatgpt_model", "openai_api_key"), shown)
    }

    @Test
    fun `a list keeps its order and is no field to type in`() {
        // Act
        val backups = setting("""{"name": "backup_models", "kind": "list", "value": "anthropic, chatgpt/gpt-6.2-sol"}""")
        val none = setting("""{"name": "backup_models", "kind": "list", "value": ""}""")

        // Assert
        assertEquals(listOf("anthropic", "chatgpt/gpt-6.2-sol"), backups.items)
        assertEquals(emptyList<String>(), none.items)
        assertFalse(backups.isTyped)
    }

    @Test
    fun `search finds a setting by all of the words, wherever they are`() {
        // Arrange
        val quiet = setting("""{"name": "quiet_hours", "group": "Notifications", "help": "No heads-ups at night."}""")

        // Act & Assert
        assertTrue(quiet.matches(Search.words("Night  quiet")))
        assertFalse(quiet.matches(Search.words("quiet mail")))
    }

    private fun listing(vararg ids: String) = DeviceListing(
        JSONObject().put("devices", JSONArray(ids.map { JSONObject().put("id", it).put("name", it) })))

    @Test
    fun `a device moves to the place of another`() {
        // Act & Assert
        assertEquals(listOf("b", "c", "a"), listing("a", "b", "c").order("a", "c"))
        assertEquals(listOf("c", "a", "b"), listing("a", "b", "c").order("c", "a"))
        assertNull(listing("a", "b").order("a", "gone"))
    }

    @Test
    fun `after losing a device the user is told what only they can do`() {
        // Act
        val words = lostWords(JSONObject("""{"sign_in_again": ["Google"], "change": ["the OpenAI key"]}"""))

        // Assert
        assertTrue(words.orEmpty().startsWith("Signed out everywhere. Sign in again here, once, to: Google."))
        assertTrue(words.orEmpty().endsWith("where you got them: the OpenAI key."))
        assertNull(lostWords(JSONObject()))
    }

    @Test
    fun `a saved secret left blank is kept, not emptied`() {
        // Arrange
        val draft = ServerDraft(
            "jira ", url = " https://jira.example.com/mcp ",
            secrets = listOf(Given("Authorization", isSaved = true), Given("X-New", "abc"), Given()))

        // Act
        val sent = JSONObject(draft.json)

        // Assert
        assertEquals("jira", sent.getString("name"))
        assertEquals("https://jira.example.com/mcp", sent.getString("url"))
        assertTrue(sent.getJSONObject("headers").isNull("Authorization"))
        assertEquals("abc", sent.getJSONObject("headers").getString("X-New"))
        assertEquals(2, sent.getJSONObject("headers").length())
    }
}
