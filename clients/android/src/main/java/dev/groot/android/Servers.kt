// Settings → MCP Servers, after the Mac's MCPSettings.swift: every server Groot uses, its own
// and the ones you add, one card each. `groot mcp` owns the registry, the checks and the
// secrets; a secret travels only on stdin and is never read back, only its name.
package dev.groot.android

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** What the morning briefing asks a server. */
class BriefingEntry(sent: JSONObject) {
    val title = sent.text("title")
    val tool = sent.text("tool")
}

class Server(sent: JSONObject) {
    val name = sent.text("name")
    /** The user's own, not one of Groot's. */
    val isAdded = sent.optBoolean("added")
    val isOn = sent.optBoolean("enabled")
    val isRequired = sent.optBoolean("required")
    /** The Groot server that alone talks to this one (Google sits behind rules). */
    val behind = sent.textOrNull("behind")
    /** Where its token comes from: "google", or "oauth" for a browser sign-in of its own. */
    val auth = sent.textOrNull("auth")
    val isSignedIn = sent.optBoolean("signed_in")
    /** Why that may stop working here, while it is the other devices that renew it. */
    val borrowed = sent.text("borrowed")
    val isAddress = sent.text("kind") == "url"
    val target = sent.text("target")
    val command = (listOf(sent.text("command")) + sent.texts("args")).joinToString(" ")
    val url = sent.text("url")
    val secrets = sent.texts("env") + sent.texts("headers")
    val briefing = sent.objects("briefing").map(::BriefingEntry)
    /** The one device it runs on, by name; empty when it runs on each. */
    val onlyOn = sent.text("only_on")

    /** A phone starts no commands: such a server runs on the user's computers. */
    val isElsewhere get() = isAdded && !isAddress
}

class Preset(sent: JSONObject) {
    val name = sent.text("name")
    val title = sent.text("title")
    val about = sent.text("about")
    val docs = sent.text("docs")
    val isCommand = sent.textOrNull("command") != null
    val command = (listOf(sent.text("command")) + sent.texts("args")).joinToString(" ")
    val url = sent.text("url")
    val secrets = sent.texts("env") + sent.texts("headers")
    private val hints = sent.optJSONObject("hints")
    val auth = sent.textOrNull("auth")

    fun hint(secret: String) = hints?.text(secret).orEmpty()
}

class ServerTool(sent: JSONObject) {
    val name = sent.text("name")
    val description = sent.text("description")
    val level = sent.text("level")
    val saysReadOnly = sent.optBoolean("says_read_only")
}

/** What a test of a server found. */
class ServerReport(sent: JSONObject) {
    val problem = sent.textOrNull("problem")
    val tools = sent.objects("tools").map(::ServerTool)
    val skipped = sent.texts("skipped")
}

/** A name and a value: a secret, or something a tool is given. */
data class Given(
    val key: String = "", val value: String = "", val hint: String = "",
    /** Saved before: blank keeps it. */
    val isSaved: Boolean = false,
)

/** A server being added or changed. */
data class ServerDraft(
    val name: String = "", val isAddress: Boolean = true, val command: String = "", val url: String = "",
    /** The address signs in through the browser (OAuth) instead of with a token. */
    val signsIn: Boolean = false,
    val secrets: List<Given> = emptyList(), val isEditing: Boolean = false, val about: String = "", val docs: String = "",
) {
    constructor(preset: Preset) : this(
        preset.name, !preset.isCommand, preset.command, preset.url, preset.auth == "oauth",
        preset.secrets.map { Given(it, hint = preset.hint(it)) }, about = preset.about, docs = preset.docs)

    constructor(server: Server) : this(
        server.name, server.isAddress, server.command, server.url, server.auth == "oauth",
        server.secrets.map { Given(it, isSaved = true) }, isEditing = true)

    /** What `groot mcp save` reads: null keeps a saved secret. */
    val json: String
        get() {
            val words = command.split(Regex("\\s+")).filter { it.isNotEmpty() }
            val kept = JSONObject()
            for (secret in secrets) if (secret.key.isNotBlank()) {
                kept.put(secret.key.trim(), if (secret.value.isEmpty() && secret.isSaved) JSONObject.NULL else secret.value)
            }
            return JSONObject()
                .put("name", name.trim())
                .put("command", if (isAddress) JSONObject.NULL else words.firstOrNull().orEmpty())
                .put("args", JSONArray(if (isAddress) emptyList() else words.drop(1)))
                .put("url", if (isAddress) url.trim() else JSONObject.NULL)
                .put("env", if (isAddress) JSONObject() else kept)
                .put("headers", if (isAddress) kept else JSONObject())
                .put("auth", if (isAddress && signsIn) "oauth" else JSONObject.NULL)
                .toString()
        }
}

/** A question for the morning briefing being written. */
data class BriefingDraft(
    val server: String, val tool: String, val title: String = "", val arguments: List<Given> = listOf(Given()),
)

class ServersModel(private val app: GrootApp) {
    var servers by mutableStateOf(emptyList<Server>())
        private set
    var presets by mutableStateOf(emptyList<Preset>())
        private set
    var reports by mutableStateOf(emptyMap<String, ServerReport>())
        private set
    var testing by mutableStateOf<String?>(null)
        private set
    var draft by mutableStateOf<ServerDraft?>(null)
    var briefing by mutableStateOf<BriefingDraft?>(null)
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set
    var failed by mutableStateOf(false)
        private set
    val signIn = BrowserSignIn()

    suspend fun reload() {
        val output = Groot.run("mcp", "list", "--json")
        servers = output.read { JSONArray(it).objects().map(::Server) } ?: return fail("Unable to load MCP servers. ${output.error}")
        presets = Groot.run("mcp", "presets").read { JSONArray(it).objects().map(::Preset) }.orEmpty()
    }

    fun add(draft: ServerDraft) {
        failed = false
        message = ""
        this.draft = draft
    }

    fun turn(server: Server, on: Boolean) =
        change("mcp", if (on) "on" else "off", server.name, done = "${server.name} turned ${if (on) "on" else "off"}.")

    fun remove(server: Server) {
        reports = reports - server.name
        change("mcp", "remove", server.name, done = "${server.name} removed.")
    }

    fun run(server: Server, onlyHere: Boolean) = change(
        "mcp", "runs-on", server.name, if (onlyHere) "here" else "everywhere",
        done = "${server.name} runs on ${if (onlyHere) "this phone, for all your devices" else "each of your devices"}.")

    fun setLevel(server: Server, tool: String, level: String) =
        change("mcp", "level", server.name, tool, level, done = "$tool set.") { look(server.name) }

    /** Adds a ready-made Google server, and those that go with it, then signs in. */
    fun connect(preset: Preset) =
        change("mcp", "connect", preset.name, done = "${preset.title} added.") { signInUnlessDone(preset.name) }

    fun save(draft: ServerDraft) {
        val name = draft.name.trim()
        val signsIn = draft.isAddress && draft.signsIn
        val done = if (signsIn || !draft.isAddress) "$name saved." else "$name saved. Test it to choose what runs at once."
        change("mcp", "save", input = draft.json, done = done) {
            this.draft = null
            // Straight to the browser: there is nothing else to do first.
            if (signsIn) signInUnlessDone(name)
        }
    }

    fun brief(draft: BriefingDraft) {
        val title = draft.title.trim()
        val given = draft.arguments.filter { it.key.isNotBlank() }.map { "${it.key.trim()}=${it.value}" }
        change("mcp", "brief", "--", draft.server, draft.tool, title, *given.toTypedArray(), done = "$title is in the morning briefing.") {
            briefing = null
        }
    }

    fun unbrief(server: Server, entry: BriefingEntry) =
        change("mcp", "unbrief", "--", server.name, entry.title, done = "${entry.title} is out of the morning briefing.")

    fun test(name: String) {
        app.scope.launch { look(name) }
    }

    private suspend fun look(name: String) {
        testing = name
        val output = Groot.run("mcp", "tools", name, "--json")
        testing = null
        val report = output.read { ServerReport(JSONObject(it)) } ?: return fail("Unable to test $name. ${output.error}")
        reports = reports + (name to report)
    }

    /** The assistant's own Google account, for calendars and mail. */
    fun signInWithGoogle() {
        app.scope.launch {
            throughBrowser("Google", "Finish signing in to the assistant's Google account in your browser…", "google-login")
        }
    }

    fun signIn(name: String) {
        app.scope.launch { signInTo(name) }
    }

    private suspend fun signInUnlessDone(name: String) {
        if (servers.firstOrNull { it.name == name }?.isSignedIn != true) signInTo(name)
    }

    private suspend fun signInTo(name: String) {
        if (throughBrowser(name, "Finish signing in to $name in your browser…", "mcp", "login", name)) look(name)
    }

    fun signOut(name: String) {
        reports = reports - name
        change("mcp", "logout", name, done = "Signed out of $name.")
    }

    fun cancelSignIn() {
        message = "Sign-in cancelled."
        app.scope.launch { signIn.cancel() }
    }

    private suspend fun throughBrowser(account: String, waiting: String, vararg command: String): Boolean {
        failed = false
        message = waiting
        val output = signIn.run(*command) ?: return false
        if (!output.ok) {
            fail("$account sign-in failed. ${output.error}")
            return false
        }
        app.restart()
        reload()
        if (!failed) message = "Signed in to $account."
        return !failed
    }

    /** A server change is a service change: the same restart as a service setting. */
    private fun change(vararg command: String, input: String? = null, done: String, then: suspend () -> Unit = {}) {
        if (busy) return
        busy = true
        failed = false
        message = "Saving…"
        app.scope.launch {
            val output = Groot.run(*command, input = input)
            if (output.ok) {
                app.restart()
                reload()
                if (!failed) message = done
            } else fail(output.error)
            busy = false
            if (output.ok) then()
        }
    }

    private fun fail(text: String) {
        failed = true
        message = text
    }
}

/** Adding a server: a ready-made one, or your own. One that is a command needs a computer. */
@Composable
fun AddServerMenu(model: ServersModel, isShared: Boolean) {
    val presets = model.presets.filter { isShared || !it.isCommand }
    val items = presets.map { preset ->
        // Google's need nothing filled in: straight to the sign-in.
        MenuItem(preset.title) { if (preset.auth == "google") model.connect(preset) else model.add(ServerDraft(preset)) }
    }
    GrootMenu(items + MenuItem("Custom…") { model.add(ServerDraft()) }) { open ->
        GrootButton("Add Server", enabled = !model.busy, icon = Icons.plus, onClick = open)
    }
}

@Composable
fun ServersPane(model: ServersModel, isShared: Boolean) {
    LaunchedEffect(Unit) { model.reload() }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        Symbol(Icons.privacy, Palette.current.accent)
        Detail(
            "Every tool from a server you add asks you first. After Test, choose which only read and may run at once. " +
                "Results always count as other people's text.")
    }
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        for (server in model.servers) ServerCard(server, isShared, model)
    }
    model.draft?.let { draft -> ServerEditor(draft, model, isShared) }
    model.briefing?.let { draft -> BriefingEditor(draft, model) }
}

@Composable
private fun ServerCard(server: Server, isShared: Boolean, model: ServersModel) = Card {
    Column(Modifier.padding(start = 14.dp, end = 14.dp, top = 6.dp, bottom = 10.dp), Arrangement.spacedBy(6.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Column(Modifier.weight(1f)) { TitleAndTags(server.name, listOf(if (server.isAdded) "Yours" else "Groot's own")) }
            GrootSwitch(server.isOn, server.name, !server.isRequired && !model.busy) { model.turn(server, it) }
        }
        Text(
            server.target, color = Palette.current.secondary, style = Typeface.code, maxLines = 1,
            overflow = TextOverflow.MiddleEllipsis)
        if (server.isRequired) Detail("${server.behind ?: "Groot"} needs it, so it stays on.")
        if (server.behind != null) Detail(
            "Only the ${server.behind} server talks to it and passes on what your rules allow. Its tools are never offered to the model.")
        if (server.isElsewhere) Detail("It is a command, so it runs on your computers. Groot here asks them.")
        if (server.auth == "google" && server.isAdded) Detail(
            "Google Drive, Docs and Sheets share one sign-in, apart from calendar and mail. Every change to a file asks you first.")
        when {
            server.auth == "google" && !server.isAdded ->
                SignInRow("Google", server.isSignedIn, model.signIn.isWaiting, model::signInWithGoogle, model::cancelSignIn)
            server.auth != null -> SignInRow(
                if (server.auth == "google") "Google" else server.name, server.isSignedIn, model.signIn.isWaiting,
                { model.signIn(server.name) }, model::cancelSignIn, { model.signOut(server.name) }, server.borrowed)
        }
        if (isShared && server.isAdded) RunsOn(server, model)
        for (entry in server.briefing) Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            Symbol(Icons.sunrise, Palette.current.accent)
            Detail("In the morning briefing: ${entry.title} (${entry.tool})", Modifier.weight(1f))
            IconButton(Icons.minus, "Take ${entry.title} out of the briefing") { model.unbrief(server, entry) }
        }
        ServerActions(server, model)
    }
    model.reports[server.name]?.let { report ->
        Hairline()
        Column(Modifier.padding(14.dp), Arrangement.spacedBy(12.dp)) { Tools(server, report, model) }
    }
}

@Composable
private fun ServerActions(server: Server, model: ServersModel) {
    val canTest = server.behind == null && !server.isElsewhere
    if (!server.isAdded && !canTest) return
    Buttons {
        if (server.isAdded) {
            IconButton(Icons.trash, "Remove ${server.name}", enabled = !model.busy) { model.remove(server) }
            // Nothing in a Google one is the user's to fill in.
            if (server.auth != "google") GrootButton("Edit", enabled = !model.busy) { model.add(ServerDraft(server)) }
        }
        if (canTest) GrootButton(
            if (model.testing == server.name) "Testing…" else "Test", enabled = model.testing == null && !model.busy,
            label = "Test ${server.name}") { model.test(server.name) }
    }
}

/** What `groot mcp list` calls the device it runs on. */
private const val HERE = "this device"

/** Where it runs. Its tools can be used from every device either way. */
@Composable
private fun RunsOn(server: Server, model: ServersModel) {
    val options = buildList {
        add("" to "Each device that can")
        // The others name themselves: only a device itself can take a server.
        if (server.onlyOn.isNotEmpty() && server.onlyOn != HERE) add(server.onlyOn to server.onlyOn)
        if (!server.isElsewhere) add(HERE to "This phone only")
    }
    if (options.size < 2) return
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Detail("Runs on")
        Picker(options, server.onlyOn, "Runs on", !model.busy) { where ->
            if (where != server.onlyOn) model.run(server, onlyHere = where.isNotEmpty())
        }
    }
}

private val LEVELS = listOf(
    "read" to "Runs at once (only reads)",
    "reversible_write" to "Asks me first",
    "irreversible_write" to "Asks me first (can't undo)",
)

@Composable
private fun Tools(server: Server, report: ServerReport, model: ServersModel) {
    when {
        report.problem != null -> ProblemLine("Didn't start: ${report.problem}", Typeface.detail)
        report.tools.isEmpty() -> Detail("It offers no tools.")
        else -> Text(
            if (report.tools.size == 1) "1 tool" else "${report.tools.size} tools", color = Palette.current.secondary, style = Typeface.key)
    }
    for (tool in report.tools) Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
        TitleAndTags(
            tool.name, listOfNotNull("says read-only".takeIf { tool.saysReadOnly }, tool.level.takeIf { !server.isAdded }),
            Typeface.body.copy(fontFamily = FontFamily.Monospace))
        if (tool.description.isNotEmpty()) Detail(tool.description, maxLines = 2)
        if (server.isAdded) Row(verticalAlignment = Alignment.CenterVertically) {
            Picker(LEVELS, tool.level, tool.name, !model.busy) { model.setLevel(server, tool.name, it) }
            if (tool.level == "read") IconButton(Icons.sunrise, "Ask this in the morning briefing") {
                model.briefing = BriefingDraft(server.name, tool.name)
            }
        }
    }
    if (report.skipped.isNotEmpty()) Detail("Skipped (names models can't use): ${report.skipped.joinToString(", ")}")
}

@Composable
private fun ServerEditor(draft: ServerDraft, model: ServersModel, isShared: Boolean) = GrootForm(
    if (draft.isEditing) "Edit ${draft.name}" else "Add an MCP server", draft.about, { model.draft = null },
    foot = { FormFoot(model, draft.name.isNotBlank(), { model.draft = null }) { model.save(draft) } },
) {
    fun change(to: ServerDraft) {
        model.draft = to
    }
    if (draft.docs.isNotEmpty()) TextButton("Read about it before adding") { Phone.browse(draft.docs) }
    LabeledField("Name") {
        GrootField(draft.name, { change(draft.copy(name = it)) }, Modifier.fillMaxWidth(), "lowercase, like jira", "Name", !draft.isEditing, isCode = true)
    }
    // A command can't run on a phone, so alone there is only the address to choose.
    if (isShared || !draft.isAddress) LabeledField("Runs as") {
        Segments(listOf(true to "A web address", false to "A command"), draft.isAddress) { change(draft.copy(isAddress = it)) }
        if (!draft.isAddress) Detail("A command runs on your computers, not on this phone.")
    }
    if (draft.isAddress) LabeledField("Address") {
        GrootField(draft.url, { change(draft.copy(url = it)) }, Modifier.fillMaxWidth(), "https://…", "Address", isCode = true)
        GrootCheckbox(draft.signsIn, "Signs in through the browser") { change(draft.copy(signsIn = it)) }
        Detail("For servers that ask you to log in (OAuth) instead of a token. Saving opens your browser to sign in.")
    } else LabeledField("Command") {
        GrootField(
            draft.command, { change(draft.copy(command = it)) }, Modifier.fillMaxWidth(), "npx -y some-mcp-server", "Command", isCode = true)
    }
    LabeledField(if (draft.isAddress) "Headers, sent with every request" else "Environment: tokens and settings") {
        GivenFields(draft.secrets, "NAME", areSecret = true) { change(draft.copy(secrets = it)) }
        Detail("Kept only on your own devices, for Groot alone, and never shown again.")
    }
}

@Composable
private fun BriefingEditor(draft: BriefingDraft, model: ServersModel) = GrootForm(
    "Ask in the morning briefing",
    "Every morning Groot runs ${draft.tool} on ${draft.server} with exactly this and puts what it says in the briefing.",
    { model.briefing = null },
    foot = { FormFoot(model, draft.title.isNotBlank(), { model.briefing = null }) { model.brief(draft) } },
) {
    LabeledField("What the briefing calls it") {
        GrootField(draft.title, { model.briefing = draft.copy(title = it) }, Modifier.fillMaxWidth(), "Weather", "What the briefing calls it")
    }
    LabeledField("What the tool is given") {
        GivenFields(draft.arguments, "name, like query", areSecret = false) { model.briefing = draft.copy(arguments = it) }
    }
}

/** Names with their values, one under the other. */
@Composable
private fun ColumnScope.GivenFields(given: List<Given>, name: String, areSecret: Boolean, change: (List<Given>) -> Unit) {
    given.forEachIndexed { index, one ->
        fun set(to: Given) = change(given.toMutableList().also { it[index] = to })
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            GrootField(one.key, { set(one.copy(key = it)) }, Modifier.weight(0.8f), name, "Name", !one.isSaved, isCode = true)
            GrootField(
                one.value, { set(one.copy(value = it)) }, Modifier.weight(1f),
                if (one.isSaved) "Saved · type to replace" else one.hint.ifEmpty { "value" }, "Value of ${one.key}", isSecret = areSecret)
            IconButton(Icons.minus, "Remove this value") { change(given.filterIndexed { at, _ -> at != index }) }
        }
    }
    GrootButton("Add a value", icon = Icons.plus) { change(given + Given()) }
}

/** The end of a form: what went wrong, then Cancel and Save. */
@Composable
private fun FormFoot(model: ServersModel, isComplete: Boolean, dismiss: () -> Unit, save: () -> Unit) {
    if (model.failed && model.message.isNotEmpty()) ProblemLine(model.message, Typeface.detail)
    Buttons {
        if (model.busy) Working()
        GrootButton("Cancel", onClick = dismiss)
        GrootButton("Save", ButtonKind.PRIMARY, isComplete && !model.busy, onClick = save)
    }
}
