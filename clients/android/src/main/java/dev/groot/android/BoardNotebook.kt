// The board's Notebook: what Groot knows about you, and every workspace with its documents,
// drawn and searchable, after the Mac's BoardNotebook, Workspace and Memory. You make and
// delete them here and add your own files, all through `groot workspace` and `groot memory`.
package dev.groot.android

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.provider.OpenableColumns
import android.text.format.Formatter
import android.webkit.MimeTypeMap
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

class Workspace(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    val summary = sent.text("summary")
    val documents = sent.objects("documents").map(::WorkspaceDocument)
}

class WorkspaceDocument(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    /** Groot's copy, for a file you added. */
    val file = sent.textOrNull("file")
    private val type = sent.text("type")
    private val isArchived = sent.text("status") == "archived"
    private val size = if (sent.isNull("size")) null else sent.optLong("size")
    private val updated = Moments.date(sent.text("updated").take(10))

    val icon = if (file == null) Icons.notebook else Icons.document

    /** "PDF, 82 kB, 26 Dec 2026", or "Report, 26 Dec 2026". */
    fun about(context: Context): String = listOfNotNull(
        if (file == null) type.replaceFirstChar(Char::uppercase) else File(file).extension.uppercase().ifEmpty { "File" },
        size?.let { Formatter.formatShortFileSize(context, it) },
        if (isArchived) "archived" else null,
        updated,
    ).joinToString(", ")
}

/** A document, or one part of it, ready to draw. */
class NotebookPage(sent: JSONObject) {
    class Section(sent: JSONObject) {
        val title = sent.text("title")
        val blocks = Block.all(sent.optJSONArray("blocks"))
        val more = sent.optBoolean("more")
    }

    class Item(sent: JSONObject) {
        val title = sent.text("title")
        val status = sent.text("status")
        val due = sent.text("due")
        val isClosed = status in setOf("done", "cancelled", "archived")
    }

    val id = sent.text("id")
    val title = sent.text("title")
    val summary = sent.text("summary")
    val file = sent.textOrNull("file")
    val blocks = Block.all(sent.optJSONArray("blocks"))
    val more = sent.optBoolean("more")
    val sections = sent.objects("sections").map(::Section)
    val items = sent.objects("items").map(::Item)
}

/** Something found by searching: a document, or a part of one. */
class NotebookFound(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    val detail = sent.text("excerpt").ifEmpty { sent.text("summary") }
    val icon = when (sent.text("kind")) {
        "space" -> Icons.folder
        "item" -> Icons.today
        else -> Icons.notebook
    }
}

class WorkspaceModel(private val app: GrootApp) : ReportingModel() {
    var spaces by mutableStateOf(emptyList<Workspace>())
        private set

    override suspend fun reload() {
        val output = Groot.run("workspace", "--json")
        spaces = output.read { JSONArray(it).objects().map(::Workspace) }
            ?: return fail("Couldn't load the workspaces. ${output.error}")
        // A file that wasn't added stays said while the list is brought up to date.
        if (!loaded) failed = false
        loaded = true
    }

    /** Makes a workspace; false if it was refused. */
    suspend fun make(title: String): Boolean = run("new", "--", title, doing = "Making $title…")

    /** Hands Groot copies of the files chosen, which it keeps, and takes the copies away. */
    fun add(files: List<Uri>, to: Workspace) {
        if (files.isEmpty() || busy) return
        app.scope.launch {
            val folder = File(app.cacheDir, "adding")
            val copies = withContext(Dispatchers.IO) { runCatching { files.map { copy(it, folder) } }.getOrNull() }
            if (copies == null) fail("The file couldn't be read.")
            else {
                val what = if (copies.size == 1) copies[0].name else "${copies.size} files"
                run("add", "--", to.id, *copies.map { it.path }.toTypedArray(), doing = "Adding $what…")
            }
            withContext(Dispatchers.IO) { folder.deleteRecursively() }
        }
    }

    private fun copy(uri: Uri, folder: File): File {
        val named = app.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)
            ?.use { if (it.moveToFirst()) it.getString(0) else null }
        // Another app says what it is called: only its last part is a name.
        val name = File(named ?: "file").name.ifEmpty { "file" }
        val place = generateSequence(0) { it + 1 }.map { File(folder, "$it/$name") }.first { !it.exists() }
        place.parentFile?.mkdirs()
        app.contentResolver.openInputStream(uri)!!.use { from -> place.outputStream().use(from::copyTo) }
        return place
    }

    /** What to say yes to before a workspace goes, for good. */
    fun deleting(space: Workspace): BoardQuestion {
        val count = space.documents.size
        val what = if (count == 0) "It is empty."
        else "Its ${if (count == 1) "document goes" else "$count documents go"} with it, and Groot's copies of your files."
        return deleting(space.id, space.title, what) {}
    }

    /** The same for one document; `then` runs as soon as you say yes. */
    fun deleting(document: WorkspaceDocument, then: () -> Unit): BoardQuestion {
        val what = if (document.file == null) "Groot can no longer use it."
        else "Groot's copy goes. Your own file stays where it is."
        return deleting(document.id, document.title, what, then)
    }

    private fun deleting(id: String, title: String, what: String, then: () -> Unit) =
        BoardQuestion("Delete $title?", "$what This can't be undone.", "Delete", isFinal = true) {
            then()
            app.scope.launch { run("delete", "--yes", "--", id, doing = "Deleting $title…") }
        }

    /** Ends with the command's own last line, such as "Added resume.pdf." */
    private suspend fun run(vararg command: String, doing: String) =
        change("workspace", *command, doing = doing) { it.orEmpty.trim().substringAfterLast('\n') }
}

class Fact(sent: JSONObject) {
    val id = sent.text("id")
    val text = sent.text("fact")
    /** How and since when Groot knows it, or empty when it doesn't say. */
    val origin: String = run {
        val source = when (sent.text("how")) {
            "asked" -> "You asked Groot to remember this"
            "learned" -> "Picked up from something you said"
            else -> "Saved"
        }
        listOfNotNull(
            sent.textOrNull("device")?.let { "Only about $it" },
            sent.textOrNull("since")?.let(Moments::date)?.let { "$source, $it" },
        ).joinToString("  ·  ")
    }
}

class MemoryModel(private val app: GrootApp) : ReportingModel() {
    var facts by mutableStateOf(emptyList<Fact>())
        private set
    var profile by mutableStateOf<String?>(null)
        private set
    val leaving = Leaving(app.scope)

    /** Said where "About you" is opened. */
    val summary: String
        get() = when {
            !loaded -> ""
            facts.isEmpty() -> "Nothing learned yet"
            facts.size == 1 -> "1 fact learned"
            else -> "${facts.size} facts learned"
        }

    override suspend fun reload() {
        val output = Groot.run("memory", "--json")
        val listing = output.read(::JSONObject) ?: return fail("Couldn't load what Groot remembers. ${output.error}")
        if (!loaded) failed = false
        facts = listing.objects("facts").map(::Fact)
        profile = listing.textOrNull("profile")
        loaded = true
    }

    /** Saves a fact in the user's own words; false if it was refused. */
    suspend fun remember(fact: String): Boolean =
        change("memory", "add", input = fact, doing = "Remembering…") { it.orEmpty.trim() }

    fun forget(fact: Fact) = leaving.takeOff(fact.id) {
        val output = Groot.run("memory", "forget", fact.id)
        reload()
        if (!output.ok) fail(output.error)
    }

    fun openProfile() {
        if (profile?.let { app.openFile(it) } == false) fail(NO_APP)
    }
}

class NotebookModel(private val app: GrootApp) {
    val spaces = WorkspaceModel(app)
    val memory = MemoryModel(app)
    /** "About you" is open. */
    var showsYou by mutableStateOf(false)
    var words by mutableStateOf("")
    var found by mutableStateOf<List<NotebookFound>?>(null)
        private set
    var page by mutableStateOf<NotebookPage?>(null)
        private set
    var problem by mutableStateOf("")
        private set

    suspend fun reload() = coroutineScope {
        launch { spaces.reload() }
        launch { memory.reload() }
        Unit
    }

    fun open(id: String) {
        app.scope.launch {
            val output = Groot.run("workspace", "--json", "show", "--", id)
            page = output.read { NotebookPage(JSONObject(it)) }
            problem = if (page == null) "Couldn't open it. ${output.error}".trim() else ""
        }
    }

    /** Back to the list, from a page or from "About you". */
    fun back() {
        page = null
        showsYou = false
    }

    /** Everything with all of the words in it, once you stop typing. */
    suspend fun search() {
        val asked = words.trim()
        if (asked.isEmpty()) {
            found = null
            return
        }
        delay(TYPING)
        val output = Groot.run("workspace", "--json", "find", "--", asked)
        found = output.read { JSONArray(it).objects().map(::NotebookFound) }.orEmpty()
        problem = output.error
    }

    fun openFile(path: String) {
        problem = if (app.openFile(path)) "" else NO_APP
    }

    /** The document a page shows, when it is one of its own and not a part of another. */
    fun document(page: NotebookPage): WorkspaceDocument? =
        spaces.spaces.asSequence().flatMap { it.documents }.firstOrNull { it.id == page.id }

    private companion object {
        const val TYPING = 250L
    }
}

private const val NO_APP = "No app on this phone opens this kind of file."

/** Shows one of Groot's own files in an app that can; false when there is none. */
private fun Context.openFile(path: String): Boolean {
    val file = File(path)
    val address = FileProvider.getUriForFile(this, "$packageName.files", file)
    val type = MimeTypeMap.getSingleton().getMimeTypeFromExtension(file.extension.lowercase())
        ?: if (file.extension == "md") "text/plain" else "*/*"
    val open = Intent(Intent.ACTION_VIEW).setDataAndType(address, type)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK)
    return try {
        startActivity(open)
        true
    } catch (_: ActivityNotFoundException) {
        false
    }
}

@Composable
fun NotebookView(model: NotebookModel, ask: (BoardQuestion) -> Unit) {
    val page = model.page
    BackHandler(model.showsYou || page != null, model::back)
    when {
        model.showsYou -> AboutYou(model.memory, model::back)
        page != null -> LibraryPage(page.title, model::back, {
            model.document(page)?.let { document ->
                IconButton(Icons.trash, "Delete ${page.title}") { ask(model.spaces.deleting(document, model::back)) }
            }
        }) { PageView(page, model) }
        else -> NotebookList(model, ask)
    }
}

/** How the last change in the notebook went, for the foot of the board. */
@Composable
fun NotebookNotice(model: NotebookModel) = ReportNotice(if (model.showsYou) model.memory else model.spaces)

private const val ABOUT_YOU = "About you"

@Composable
private fun NotebookList(model: NotebookModel, ask: (BoardQuestion) -> Unit) = LibraryList(model.problem) {
    var isMaking by remember { mutableStateOf(false) }
    LaunchedEffect(model.words) { model.search() }
    Row(horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically) {
        GrootField(model.words, { model.words = it }, Modifier.weight(1f), "Search your workspaces")
        IconButton(Icons.plus, "Make a workspace") { isMaking = !isMaking }
    }
    if (isMaking) LibraryField("A new workspace, like “Job applications”", "Make", model.spaces.busy, Modifier.takingFocus()) { title ->
        model.spaces.make(title).also { if (it) isMaking = false }
    }
    val found = model.found
    if (found != null) {
        LibraryRows {
            if (found.isEmpty()) LibraryNote("Nothing has all of these words.")
            Rows(found) { LibraryRow(it.icon, it.title, it.detail) { model.open(it.id) } }
        }
        return@LibraryList
    }
    LibraryRows { LibraryRow(Icons.person, ABOUT_YOU, model.memory.summary) { model.showsYou = true } }
    LibraryWaiting(model.spaces)
    if (model.spaces.loaded && model.spaces.spaces.isEmpty()) {
        LibraryNote("No workspaces yet. Make one with the plus button, then add files such as your resume to it, or ask Groot to keep notes on something.")
    }
    for (space in model.spaces.spaces) SpaceSection(space, model, ask)
    if (model.spaces.spaces.isNotEmpty()) LibraryNote(
        "Groot reads PDF, Word, PowerPoint, Excel and text files, and can attach any file. " +
            "What it reads for a task goes to your model provider.")
}

/** One workspace: its documents, and a way to add files. */
@Composable
private fun SpaceSection(space: Workspace, model: NotebookModel, ask: (BoardQuestion) -> Unit) =
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        val context = LocalContext.current
        val choose = rememberLauncherForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) {
            model.spaces.add(it, space)
        }
        LibraryHeading(space.title) {
            IconButton(Icons.plus, "Add files to ${space.title}", enabled = !model.spaces.busy) { choose.launch(arrayOf("*/*")) }
            IconButton(Icons.trash, "Delete ${space.title}", enabled = !model.spaces.busy) { ask(model.spaces.deleting(space)) }
        }
        if (space.summary.isNotEmpty()) Detail(space.summary, Modifier.padding(start = 4.dp))
        LibraryRows {
            if (space.documents.isEmpty()) LibraryNote("Empty. Add files with the plus button.")
            Rows(space.documents) { LibraryRow(it.icon, it.title, it.about(context)) { model.open(it.id) } }
        }
    }

@Composable
private fun PageView(page: NotebookPage, model: NotebookModel) {
    val palette = Palette.current
    BoardSheet {
        // A file's is only the start of its text.
        if (page.file == null && page.summary.isNotEmpty()) Detail(page.summary)
        BlocksView(page.blocks)
        if (page.more) GoesOn()
        if (page.blocks.isEmpty() && page.sections.isEmpty() && page.items.isEmpty()) LibraryNote("There is no text in it.")
        page.file?.let { file -> GrootButton("Open the File") { model.openFile(file) } }
    }
    for (section in page.sections) BoardSheet {
        Text(section.title, style = Typeface.title)
        BlocksView(section.blocks)
        if (section.more) GoesOn()
    }
    if (page.items.isNotEmpty()) BoardSheet {
        for (item in page.items) Row(
            Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp), Alignment.CenterVertically,
        ) {
            Symbol(if (item.isClosed) Icons.done else Icons.circle, if (item.isClosed) palette.accent else palette.secondary)
            Text(
                item.title, Modifier.weight(1f), if (item.isClosed) palette.secondary else palette.text, style = Typeface.body,
                textDecoration = if (item.isClosed) TextDecoration.LineThrough else null,
            )
            if (item.due.isNotEmpty()) Tag(item.due)
            if (item.status.isNotEmpty() && item.status !in setOf("open", "done")) Tag(item.status)
        }
    }
}

@Composable
private fun GoesOn() = LibraryNote("It goes on. This is only the first part.")

/** What Groot has learned about you, to read, add to and forget. Only your own words get in
 * this way: nothing read from mail, calendar or the screen. */
@Composable
private fun AboutYou(model: MemoryModel, back: () -> Unit) = LibraryPage(ABOUT_YOU, back) {
    LibraryField("Such as “Ariel is my manager”", "Remember", model.busy, take = model::remember)
    LibraryWaiting(model)
    if (model.loaded) LibraryRows {
        if (model.facts.isEmpty()) LibraryNote("Nothing yet. Tell Groot something about yourself, here or when you ask it something.")
        Rows(model.facts) { fact -> FactRow(fact, fact.id in model.leaving, { model.forget(fact) }) { model.leaving.undo(fact.id) } }
    }
    if (model.profile != null) Row(
        Modifier.padding(horizontal = 4.dp), Arrangement.spacedBy(10.dp), Alignment.CenterVertically,
    ) {
        Detail("Groot also reads what you wrote yourself in profile.md.", Modifier.weight(1f))
        GrootButton("Open", label = "Open profile.md", onClick = model::openProfile)
    }
}

@Composable
private fun FactRow(fact: Fact, isLeaving: Boolean, forget: () -> Unit, undo: () -> Unit) = Row(
    Modifier.fillMaxWidth().padding(start = 14.dp, end = 4.dp, top = 6.dp, bottom = 6.dp), verticalAlignment = Alignment.CenterVertically,
) {
    Column(Modifier.weight(1f), Arrangement.spacedBy(2.dp)) {
        Text(
            fact.text, style = Typeface.body, color = if (isLeaving) Palette.current.secondary else Palette.current.text,
            textDecoration = if (isLeaving) TextDecoration.LineThrough else null,
        )
        if (fact.origin.isNotEmpty()) Detail(fact.origin)
    }
    Box { if (isLeaving) UndoButton(undo) else IconButton(Icons.trash, "Forget this: ${fact.text}", onClick = forget) }
}
