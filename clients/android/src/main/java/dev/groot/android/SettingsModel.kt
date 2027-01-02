// What the settings hold and how a change is saved, after `Preferences` in the Mac's
// Settings.swift. `groot settings` owns the choices, the checks and the defaults; a secret
// travels only on stdin and is never read back.
package dev.groot.android

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.graphics.vector.ImageVector
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** One setting, as `groot settings --json` lists it. */
class Setting(sent: JSONObject) {
    val name = sent.text("name")
    val group = sent.text("group")
    val section = sent.textOrNull("section")
    val help = sent.text("help")
    val scope = sent.text("scope")
    val kind = sent.text("kind")
    /** Shown when any of these settings has one of these values. */
    private val conditions = sent.optJSONObject("when")?.let { all -> all.keys().asSequence().associateWith(all::texts) }.orEmpty()
    /** The model provider it is for: shown only while that one is in use. */
    private val provider = sent.textOrNull("provider")
    val note = sent.text("note")
    val value = words(sent.opt("value"))
    /** What it goes back to; null when there is no usual value. */
    val usual = if (sent.isNull("default")) null else words(sent.opt("default"))
    val choices = sent.texts("choices")
    private val labels = sent.optJSONObject("labels")
    /** Values worth offering for free text; any other goes too. */
    val suggestions = sent.texts("suggestions")
    private val range = sent.text("range")
    private val examples = sent.texts("examples")
    val fromEnvironment = sent.optBoolean("from_environment")
    val isChanged = sent.optBoolean("in_env_file") && usual != null
    /** The same on all of the user's devices, and whether this phone has its own of it. */
    val isEverywhere = sent.optBoolean("everywhere")
    val isOnlyHere = sent.optBoolean("only_here")

    val initial get() = if (kind == "secret") "" else value
    val isTyped get() = kind !in setOf("bool", "choice", "multiselect", "list")
    /** The values of one that holds several. */
    val items get() = value.split(",").map(String::trim).filter { it.isNotEmpty() }

    /** `google_client_id` in Google is "Client ID": the group's own name is dropped, and the
     * short forms are spelled out. */
    val title: String
        get() {
            TITLES[name]?.let { return it }
            val words = name.split("_")
            val rest = if (words.size > 1 && words[0] == group.lowercase() && words.drop(1) != listOf("enabled")) words.drop(1) else words
            return rest.joinToString(" ") { SPELLED[it] ?: it }.replaceFirstChar(Char::uppercase)
        }

    /** One line under the help: "Takes 5 to 300 · Default 20". What a change restarts is said
     * once, at the foot: here it is always the same. */
    val hint: String
        get() = listOf(
            if (range.isEmpty()) "" else "Takes $range",
            if (examples.isEmpty()) "" else "For example ${examples.joinToString(" or ")}",
            if (kind == "secret" || !isTyped || usual.isNullOrEmpty()) "" else "Default $usual",
        ).filter { it.isNotEmpty() }.joinToString("  ·  ")

    fun label(choice: String) = labels?.textOrNull(choice) ?: choice

    fun isVisible(catalog: Catalog): Boolean {
        if (provider != null && provider !in catalog.providers) return false
        return conditions.isEmpty() || conditions.any { (name, allowed) -> catalog[name]?.value in allowed }
    }

    fun matches(words: List<String>) =
        Search.matches(words, listOf(title, name, help, group, section.orEmpty()) + choices.map(::label))

    private fun words(value: Any?): String = when (value) {
        null, JSONObject.NULL -> "none"
        is JSONArray -> value.texts().joinToString(", ")
        is Double -> if (value % 1 == 0.0) value.toLong().toString() else value.toString()
        else -> value.toString()
    }

    private companion object {
        /** Settings whose own name says too little. */
        val TITLES = mapOf(
            "act_when_asked" to "Do what I ask without asking again",
            "action_ttl_minutes" to "Minutes a change waits for your yes",
            "notify_channel" to "Notification channels",
            "journal_days" to "Days past conversations are kept",
            "trace_enabled" to "Keep the timeline",
            "trace_retention_days" to "Days the timeline is kept",
            "retention_days" to "Days mail records are kept",
            "task_retention_days" to "Days finished tasks are kept",
            "device_name" to "Name of this device",
            "can_be_master" to "Can be the master",
            "takes_work" to "Takes work from the others",
            "notify_where" to "Which device speaks up",
            "notify_devices" to "The devices that speak up",
            "device_relay" to "Connecting away from home",
            "device_relay_url" to "Address of your relay",
            "device_relay_token" to "Word your relay asks for",
        )
        val SPELLED = mapOf(
            "llm" to "LLM", "api" to "API", "url" to "URL", "id" to "ID", "ttl" to "TTL", "openai" to "OpenAI",
            "chatgpt" to "ChatGPT", "compat" to "compatible", "dir" to "folder", "stt" to "speech to text",
            "tts" to "text to speech",
        )
    }
}

object Search {
    fun words(query: String) = query.lowercase().split(Regex("\\s+")).filter { it.isNotEmpty() }

    /** Whether every word is somewhere in these texts. */
    fun matches(words: List<String>, texts: List<String>): Boolean {
        val text = texts.joinToString(" ").replace("_", " ").lowercase()
        return words.all { it in text }
    }
}

class QuietNotice(val name: String, val fate: String, val detail: String)

class Catalog(sent: JSONObject) {
    /** Whether the user's devices share their settings. */
    val isShared = sent.optBoolean("shared")
    val isSignedInToChatGPT = sent.optBoolean("chatgpt_signed_in")
    /** Why that may stop working here, while it is the other devices that renew it. */
    val chatGPTBorrowed = sent.text("chatgpt_borrowed")
    /** The model providers in use: the one that answers and the backups'. */
    val providers = sent.texts("providers")
    val settings = sent.objects("settings").map(::Setting)
    private val quiet = sent.optJSONObject("quiet_hours") ?: JSONObject()
    val quietSummary = quiet.text("summary")
    val quietNotices = quiet.objects("notices").map { QuietNotice(it.text("name"), it.text("fate"), it.text("detail")) }

    operator fun get(name: String) = settings.firstOrNull { it.name == name }

    /** What a page shows, in the parts it is divided into; one without a name when it isn't. */
    fun parts(page: String): List<Pair<String, List<Setting>>> {
        val shown = settings.filter { it.group == page && it.isVisible(this) }
        if (shown.none { it.section != null }) return if (shown.isEmpty()) emptyList() else listOf("" to shown)
        val parts = shown.groupBy { it.section ?: "Other" }
        return parts.toList().sortedWith(compareBy({ (name, _) -> ORDER.indexOf(name).let { if (it < 0) ORDER.size else it } }, { it.first }))
    }

    private companion object {
        val ORDER = listOf("Speaking", "Listening", "Conversation", "Audio", "Connection", "Model limits", "Files and tools")
    }
}

/** A page of the settings: its place in the list, its symbol and one line about it. A group
 * the service adds later still shows, after these, plainly. */
class Section(val title: String, val icon: ImageVector, val about: String) {
    companion object {
        const val GENERAL = "General"
        const val NOTIFICATIONS = "Notifications"
        const val CHAT_APPS = "Chat Apps"
        const val DEVICES = "Devices"
        const val VOICE = "Voice"
        const val SERVERS = "MCP Servers"
        const val APPROVALS = "Approvals"
        const val PRIVACY = "Privacy"

        val known = listOf(
            Section(GENERAL, Icons.general, "How Groot looks, and when a question follows up."),
            Section("Model", Icons.model, "Which model answers, and how hard it works."),
            Section("Google", Icons.calendar, "The assistant's Google account: calendars and mail."),
            Section("Holds", Icons.hold, "Time Groot proposes to keep free on your calendar."),
            Section("Schedule", Icons.clock, "When briefings and mail alerts happen."),
            Section(NOTIFICATIONS, Icons.bell, "Where briefings, alerts and reminders reach you."),
            Section(CHAT_APPS, Icons.chat, "Talk to Groot from a chat app, and get every notification there."),
            Section(DEVICES, Icons.devices, "Your other machines with Groot on them, and how they reach each other."),
            Section(VOICE, Icons.voice, "How Groot listens and speaks."),
            Section(SERVERS, Icons.server, "Every server Groot uses: its own, and the ones you add."),
            Section(APPROVALS, Icons.approvals, "What Groot does without asking you first."),
            Section(PRIVACY, Icons.privacy, "What Groot keeps about you, for how long, and deleting it."),
            Section("Advanced", Icons.advanced, "Connections, limits and folders. Most people never change these."),
        )

        /** With the pages this phone fills itself, whatever the service lists. */
        fun all(catalog: Catalog): List<Section> {
            val groups = (listOf(GENERAL, DEVICES, VOICE, SERVERS, APPROVALS, PRIVACY) + catalog.settings.map { it.group }).distinct()
            return known.filter { it.title in groups } +
                groups.filter { group -> known.none { it.title == group } }.map { Section(it, Icons.group, "") }
        }
    }
}

/** How one channel's test went. */
class ChannelTest(val ok: Boolean, val message: String)

/** A sign-in that opens the browser and waits for it, one at a time, and can be called off. */
class BrowserSignIn {
    private var command by mutableStateOf<List<String>?>(null)
    val isWaiting get() = command != null

    /** What came of it; null when it was called off. */
    suspend fun run(vararg arguments: String): Groot.Output? {
        val mine = arguments.toList()
        command = mine
        // The browser takes the screen, so the app goes to sleep unless it is kept awake.
        val output = Awake.during { Groot.run(*arguments) }
        if (command !== mine) return null
        command = null
        return output
    }

    suspend fun cancel() {
        val waiting = command ?: return
        command = null
        Groot.callOff(*waiting.toTypedArray())
    }
}

class SettingsModel(private val app: GrootApp) {
    var isOpen by mutableStateOf(false)
        private set
    /** The page shown; null: the list of them. */
    var page by mutableStateOf<String?>(null)
    var query by mutableStateOf("")

    var catalog by mutableStateOf<Catalog?>(null)
        private set
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set
    var failed by mutableStateOf(false)
        private set
    /** Bumped with each new catalog: fields start again from what is saved. */
    var revision by mutableIntStateOf(0)
        private set
    /** Suggestions that take asking (the models a provider lists), by setting. */
    private var asked by mutableStateOf(emptyMap<String, List<String>>())
    var channelTests by mutableStateOf(emptyMap<String, ChannelTest>())
        private set

    val signIn = BrowserSignIn()
    val devices = DevicesModel(app)
    val approvals = ApprovalsModel(app)
    val privacy = PrivacyModel()
    val servers = ServersModel(app)

    fun open(page: String? = null) {
        isOpen = true
        this.page = page
        query = ""
        if (busy || signIn.isWaiting) return
        message = ""
        failed = false
        channelTests = emptyMap()
        app.scope.launch { reload() }
        // Slower (it may ask the model provider): fills in the menus when it arrives.
        app.scope.launch {
            asked = Groot.run("settings", "suggest").read { found ->
                JSONObject(found).let { all -> all.keys().asSequence().associateWith(all::texts) }
            } ?: return@launch
        }
    }

    fun close() {
        isOpen = false
    }

    /** One step back: out of a search or a page, then out of the settings. */
    fun back() = when {
        query.isNotEmpty() -> query = ""
        page != null -> page = null
        else -> close()
    }

    suspend fun reload() {
        val output = Groot.run("settings", "--json")
        val found = output.read { Catalog(JSONObject(it)) } ?: return fail("Unable to load settings. ${output.error}")
        catalog = found
        revision++
    }

    fun retry() {
        failed = false
        app.scope.launch { reload() }
    }

    fun suggestions(entry: Setting): List<String> {
        val offered = asked[entry.name].orEmpty() + entry.suggestions
        val current = if (offered.isEmpty() || entry.kind == "list") "" else entry.value
        return (offered + current).filter { it.isNotEmpty() }.distinct()
    }

    /** Saves one setting (null: its default again); false if it was refused. `here`: for this
     * phone alone, whatever the other devices have. */
    suspend fun save(entry: Setting, value: String?, here: Boolean = false): Boolean {
        busy = true
        failed = false
        message = "Saving ${entry.title}…"
        try {
            val command = listOf("settings", if (value == null) "unset" else "set", entry.name) + if (here) listOf("--here") else emptyList()
            val output = Groot.run(*command.toTypedArray(), input = value)
            if (!output.ok) {
                fail(output.error)
                return false
            }
            // An earlier result says nothing about the new destination.
            if (entry.group == Section.NOTIFICATIONS || entry.group == Section.CHAT_APPS) channelTests = emptyMap()
            applied("${entry.title} saved.")
            return true
        } finally {
            busy = false
        }
    }

    /** ChatGPT's own sign-in, in the browser. It is this phone's: another device's stays as
     * it is, since two that renew one would end it. */
    fun signInWithChatGPT() {
        failed = false
        message = "Finish signing in to ChatGPT in your browser…"
        app.scope.launch {
            val output = signIn.run("chatgpt-login", "--here") ?: return@launch
            if (output.ok) applied("Signed in with ChatGPT.") else fail("ChatGPT sign-in failed. ${output.error}")
        }
    }

    fun cancelSignIn() {
        message = "Sign-in cancelled."
        app.scope.launch { signIn.cancel() }
    }

    fun signOutOfChatGPT() {
        failed = false
        message = "Signing out of ChatGPT…"
        app.scope.launch {
            val output = Groot.run("chatgpt-logout", "--here")
            if (output.ok) applied("Signed out of ChatGPT.") else fail("Couldn't sign out. ${output.error}")
        }
    }

    /** Sends a test message to one channel, or to each selected one. */
    fun testNotifications(channel: String? = null) {
        busy = true
        failed = false
        message = "Sending a test message…"
        app.scope.launch {
            val output = Groot.run(*listOfNotNull("notify-test", channel, "--json").toTypedArray())
            val results = output.read { found ->
                JSONArray(found).objects().associate { it.text("channel") to ChannelTest(it.optBoolean("ok"), it.text("message")) }
            }
            busy = false
            if (results == null) return@launch fail(output.error)
            channelTests = channelTests + results
            val broken = results.values.count { !it.ok }
            if (broken == 0) message = "Test sent." else fail("$broken of ${results.size} failed: see above.")
        }
    }

    private suspend fun applied(done: String) {
        app.restart()
        reload()
        if (!failed) message = done
    }

    private fun fail(text: String) {
        failed = true
        message = text
    }
}
