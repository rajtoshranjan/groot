// The board's Tools, with the skills beside them (Skills.kt): the small tools Groot wrote for itself, what each may reach, its script
// and what it returned lately, after the Mac's MadeTools.swift. It reads and changes them only
// through `groot tools`. Which model writes them is in Settings.
package dev.groot.android

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

class MadeTool(sent: JSONObject) {
    class Timer(sent: JSONObject) {
        val id = sent.text("id")
        val words = "${sent.text("title")}: ${sent.textOrNull("repeats") ?: moment(sent.text("next"))}"
        val isPaused = sent.optBoolean("paused")
    }

    val id = sent.text("id")
    val name = sent.text("name")
    val purpose = sent.text("purpose")
    val script = sent.text("script")
    val isOn = sent.optBoolean("on")
    val sites = sent.texts("sites")
    val folders = sent.texts("folders")
    val uses = sent.texts("uses")
    /** The other device its folders are on, by name; empty when they are on this one. */
    val foldersOn = sent.text("folders_on")
    val lastError = sent.text("last_error")
    val canGoBack = sent.optBoolean("can_go_back")
    val timers = sent.objects("timers").map(::Timer)
    val made = "Made ${moment(sent.text("made"))}" + (sent.textOrNull("changed")?.let { ", changed ${moment(it)}" } ?: "")

    /** `exchange_rate` is "Exchange rate". */
    val title = words(name)
    /** Said when it can take something of yours to a website. */
    val warning = warning(sites, folders, uses)

    /** "Reads api.example.com · 12 runs, last 26 Dec, 09:14". */
    val summary: String = run {
        val reach = sites + folders.map(::short)
        val reads = when {
            reach.isNotEmpty() -> "Reads ${reach.joinToString()}"
            uses.isEmpty() -> "Reaches nothing"
            else -> "Uses Groot's own tools"
        }
        val runs = sent.optInt("runs")
        val last = sent.textOrNull("last_run")
        if (last == null) "$reads · not run yet" else "$reads · ${if (runs == 1) "1 run" else "$runs runs"}, last ${moment(last)}"
    }

    companion object {
        fun warning(sites: List<String>, folders: List<String>, uses: List<String>): String? {
            val yours = folders.map(::short) + uses.map(::words)
            if (sites.isEmpty() || yours.isEmpty()) return null
            return "It can read ${yours.joinToString()} and send requests to ${sites.joinToString()}."
        }

        /** `rules__schedule` is "Schedule", `exchange_rate` is "Exchange rate". */
        fun words(name: String): String =
            name.substringAfterLast("__").replace('_', ' ').replaceFirstChar(Char::uppercase)

        /** A folder of yours on whichever device it is on: "~/Notes". */
        fun short(folder: String): String = folder.replace(Regex("^/(Users|home)/[^/]+"), "~")

        fun moment(text: String): String = Moments.parse(text)?.let(Moments::moment) ?: text
    }
}

class MadeToolsModel(private val app: GrootApp) : ReportingModel() {
    var tools by mutableStateOf(emptyList<MadeTool>())
        private set
    /** Why none of them can run on this phone; empty when they can. */
    var whyNot by mutableStateOf("")
        private set
    /** Deleted a moment ago, still shown with Undo. */
    var deleted by mutableStateOf<MadeTool?>(null)
        private set
    /** The one that is open. */
    var shown by mutableStateOf<String?>(null)

    override suspend fun reload() {
        val output = Groot.run("tools", "--json")
        val listing = output.read(::JSONObject) ?: return fail("Couldn't load the tools Groot made. ${output.error}")
        if (!loaded) failed = false
        tools = listing.objects("tools").map(::MadeTool)
        whyNot = listing.text("why_not")
        loaded = true
    }

    fun turn(tool: MadeTool, on: Boolean) = run(if (on) "on" else "off", tool.id) { "${tool.title} is ${if (on) "on" else "off"}." }
    fun goBack(tool: MadeTool) = run("back", tool.id) { "Back to the script before." }
    fun cancel(timer: MadeTool.Timer) = run("cancel-timer", timer.id) { "Timer cancelled." }
    fun remove(access: String, from: MadeTool) =
        run("remove-access", from.id, access) { "${from.title} can no longer read ${MadeTool.short(access)}, and is off." }

    fun delete(tool: MadeTool) {
        app.scope.launch {
            // Said by the line with Undo.
            if (!change("tools", "delete", tool.id) { "" }) return@launch
            deleted = tool
            delay(UNDO)
            if (deleted === tool) deleted = null
        }
    }

    fun undoDelete() {
        val tool = deleted ?: return
        deleted = null
        run("restore", tool.id) { "${tool.title} is back." }
    }

    private fun run(vararg command: String, done: () -> String) {
        app.scope.launch { change("tools", *command) { done() } }
    }

    private companion object {
        const val UNDO = 6000L
    }
}

@Composable
fun ToolsView(model: MadeToolsModel, skills: SkillsModel, outputs: OutputsModel) {
    val tool = model.tools.firstOrNull { it.id == model.shown }
    val skill = skills.find(skills.shown)
    val writing = skills.writing
    val back = {
        if (writing != null) skills.writing = null
        else {
            skills.shown = null
            model.shown = null
        }
    }
    BackHandler(writing != null || skill != null || tool != null, back)
    when {
        writing != null -> SkillEditor(writing, skills)
        skill != null -> SkillPage(skill, skills, back)
        tool != null -> ToolPage(tool, model, outputs, back)
        else -> ToolList(model, skills)
    }
}

@Composable
fun ToolsNotice(model: MadeToolsModel, skills: SkillsModel) {
    val tool = model.deleted
    val skill = skills.deleted
    when {
        tool != null -> Deleted(tool.title, model::undoDelete)
        skill != null -> Deleted("“${skill.title}”", skills::undoDelete)
        skills.message.isEmpty() || !skills.loaded -> ReportNotice(model)
        else -> ReportNotice(skills)
    }
}

@Composable
private fun Deleted(title: String, undo: () -> Unit) = Notice {
    Row(verticalAlignment = Alignment.CenterVertically) {
        Detail("Deleted $title.", Modifier.weight(1f), maxLines = 1)
        UndoButton(undo)
    }
}

@Composable
private fun ToolList(model: MadeToolsModel, skills: SkillsModel) = LibraryList {
    SkillDrafts(skills)
    LibraryHeading("Tools", model.tools.size)
    LibraryWaiting(model)
    if (model.loaded && model.tools.isEmpty() && model.whyNot.isEmpty()) LibraryNote(
        "None yet. When you ask for something Groot can't do, like “What's the rupee at against the dollar?”, " +
            "it writes a small tool for it, asks you before it reads a new website or folder, and keeps it here for next time.")
    if (model.whyNot.isNotEmpty()) LibraryNote(model.whyNot)
    if (model.tools.isNotEmpty()) LibraryRows {
        Rows(model.tools) { tool ->
            LibraryRow(if (tool.isOn) Icons.tools else Icons.paused, tool.title, tool.purpose + if (tool.isOn) "" else " Turned off.") {
                model.shown = tool.id
            }
        }
    }
    SkillList(skills)
}

@Composable
private fun ToolPage(tool: MadeTool, model: MadeToolsModel, outputs: OutputsModel, back: () -> Unit) = LibraryPage(tool.title, back, {
    GrootSwitch(tool.isOn, if (tool.isOn) "Turn it off, and its timers" else "Turn it on", !model.busy) { model.turn(tool, it) }
    IconButton(Icons.trash, "Delete this tool and its timers", enabled = !model.busy) { model.delete(tool) }
}) {
    LaunchedEffect(tool.id) { outputs.reload() }
    BoardSheet {
        Text(tool.purpose, style = Typeface.body)
        Detail(tool.summary)
        if (tool.warning != null) WarningLine(tool.warning)
        if (tool.lastError.isNotEmpty()) LibraryProblem("The last run failed (${tool.lastError}). Ask Groot to fix it.")
        if (tool.sites.isNotEmpty() || tool.folders.isNotEmpty() || tool.uses.isNotEmpty() || tool.timers.isNotEmpty()) {
            Hairline()
            Access(tool, model)
        }
    }
    BoardSheet {
        Text("Script", style = Typeface.title)
        ScriptView(tool.script)
        Detail(tool.made)
        if (tool.canGoBack) GrootButton("Go Back to the One Before", enabled = !model.busy) { model.goBack(tool) }
    }
    val returned = outputs.all.filter { it.madeTool == tool.name }
    if (returned.isNotEmpty()) {
        LibraryHeading("What it returned")
        returned.forEachIndexed { index, output -> OutputView(output, startsOpen = index == 0) }
    }
}

/** What it may reach and when it runs, each with the way to take it away. */
@Composable
private fun Access(tool: MadeTool, model: MadeToolsModel) = Column {
    @Composable
    fun row(name: String, text: String, problem: String = "", remove: String = "", action: (() -> Unit)? = null) = Row(
        Modifier.fillMaxWidth().heightIn(min = 32.dp), Arrangement.spacedBy(14.dp), Alignment.CenterVertically,
    ) {
        Detail(name, Modifier.widthIn(min = 58.dp), align = TextAlign.End)
        Column(Modifier.weight(1f)) {
            Detail(text, color = Palette.current.text)
            if (problem.isNotEmpty()) Detail(problem, color = Palette.current.problem)
        }
        if (action != null) Box { IconButton(Icons.close, remove, enabled = !model.busy, onClick = action) }
    }
    val takeAway = "Take this away, which turns the tool off"
    for (site in tool.sites) row("Website", site, remove = takeAway) { model.remove(site, tool) }
    for (folder in tool.folders) row("Folder", MadeTool.short(folder), remove = takeAway) { model.remove(folder, tool) }
    if (tool.foldersOn.isNotEmpty()) row("Runs on", "${tool.foldersOn}, where its folder is")
    if (tool.uses.isNotEmpty()) row("Uses", tool.uses.joinToString(transform = MadeTool::words))
    for (timer in tool.timers) row(
        "Timer", timer.words,
        if (timer.isPaused) "Stopped: the tool kept failing. Turn it off and on to try again." else "", "Cancel this timer",
    ) { model.cancel(timer) }
}
