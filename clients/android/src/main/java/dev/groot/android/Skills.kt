// The board's Tools, its other half: how things are done for you, as Groot was taught or
// worked out by itself, after the Mac's Skills.swift. What may hold other people's words
// waits here as a draft, and does nothing until you keep it. It reads and changes them only
// through `groot skills`, and what you write travels on stdin.
package dev.groot.android

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import org.json.JSONObject

class Skill(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    /** When Groot is to use it. */
    val applies = sent.text("when")
    val how = sent.text("how")
    val isOn = sent.optBoolean("on")
    val canGoBack = sent.optBoolean("can_go_back")
    val made = "Made ${MadeTool.moment(sent.text("made"))}" +
        (sent.textOrNull("changed")?.let { ", changed ${MadeTool.moment(it)}" } ?: "")
    val isDraft = sent.has("changes")
    /** For a draft: the title of the skill it would change, or nothing when it is a new one. */
    val changes = sent.text("changes")

    /** "You taught Groot this · used 12 times, last 26 Dec, 09:14". */
    val summary: String = run {
        val origin = if (sent.optBoolean("learned")) "Groot worked this out" else "You taught Groot this"
        val uses = sent.optInt("uses")
        val last = sent.textOrNull("last_used")
        if (last == null || uses == 0) "$origin · not used yet"
        else "$origin · used ${if (uses == 1) "once" else "$uses times"}, last ${MadeTool.moment(last)}"
    }

    /** What keeping a draft does. */
    val asks = if (changes.isEmpty()) "New. Groot goes by it once you keep it." else "Changes “$changes”, once you keep it."
}

/** One as you write it. Without an id it is a new one. */
data class SkillText(val title: String = "", val applies: String = "", val how: String = "", val id: String = "") {
    /** As `groot skills save` reads it: one line. */
    val line: String get() = JSONObject().put("title", title).put("when", applies).put("how", how).put("id", id).toString()
    val isWhole: Boolean get() = listOf(title, applies, how).all(String::isNotBlank)
}

class SkillsModel(private val app: GrootApp) : ReportingModel() {
    var skills by mutableStateOf(emptyList<Skill>())
        private set
    /** What Groot worked out and waits for your yes. */
    var drafts by mutableStateOf(emptyList<Skill>())
        private set
    /** Deleted a moment ago, still shown with Undo. */
    var deleted by mutableStateOf<Skill?>(null)
        private set
    /** The one that is open. */
    var shown by mutableStateOf<String?>(null)
    /** The one being written or changed. */
    var writing by mutableStateOf<SkillText?>(null)

    override suspend fun reload() {
        val output = Groot.run("skills", "--json")
        val listing = output.read(::JSONObject) ?: return fail("Couldn't load Groot's skills. ${output.error}")
        if (!loaded) failed = false
        skills = listing.objects("skills").map(::Skill)
        drafts = listing.objects("drafts").map(::Skill)
        loaded = true
    }

    fun find(id: String?): Skill? = (drafts + skills).firstOrNull { it.id == id }

    /** The one a draft would take the place of. */
    fun changedBy(draft: Skill): Skill? = if (draft.isDraft) skills.firstOrNull { it.title == draft.changes } else null

    fun turn(skill: Skill, on: Boolean) = run(if (on) "on" else "off", skill.id) { "“${skill.title}” is ${if (on) "on" else "off"}." }
    fun goBack(skill: Skill) = run("back", skill.id) { "Back to how it was before." }
    fun keep(draft: Skill) = run("keep", draft.id) { "Kept. Groot goes by “${draft.title}” from now on." }

    fun save(text: SkillText) {
        app.scope.launch { if (change("skills", "save", input = text.line) { "Saved." }) writing = null }
    }

    fun delete(skill: Skill) {
        app.scope.launch {
            // Said by the line with Undo.
            if (!change("skills", "delete", skill.id) { "" }) return@launch
            deleted = skill
            delay(UNDO)
            if (deleted === skill) deleted = null
        }
    }

    fun undoDelete() {
        val skill = deleted ?: return
        deleted = null
        run("restore", skill.id) { "“${skill.title}” is back." }
    }

    private fun run(vararg command: String, done: () -> String) {
        app.scope.launch { change("skills", *command) { done() } }
    }

    private companion object {
        const val UNDO = 6000L
    }
}

/** What waits for your yes, above everything else on the page. */
@Composable
fun SkillDrafts(model: SkillsModel) {
    if (model.drafts.isEmpty()) return
    LibraryHeading("Waiting for you", model.drafts.size)
    SkillRows(model.drafts) { model.shown = it.id }
}

@Composable
fun SkillList(model: SkillsModel) {
    LibraryHeading("Skills", model.skills.size) {
        IconButton(Icons.plus, "Write a skill") { model.writing = SkillText() }
    }
    LibraryWaiting(model)
    if (model.loaded && model.skills.isEmpty()) LibraryNote(
        "None yet. Tell Groot how you like something done, like “From now on, start my reports with the numbers”, or write it " +
            "down here. What took Groot some finding out it can keep by itself: that is in Settings → Privacy.")
    if (model.skills.isNotEmpty()) SkillRows(model.skills) { model.shown = it.id }
}

@Composable
private fun SkillRows(skills: List<Skill>, open: (Skill) -> Unit) = LibraryRows {
    Rows(skills) { skill ->
        LibraryRow(
            if (skill.isDraft) Icons.waiting else if (skill.isOn) Icons.skill else Icons.paused, skill.title,
            if (skill.isDraft) skill.asks else (if (skill.isOn) "" else "Turned off. ") + skill.applies,
            tint = if (skill.isDraft) Palette.current.waiting else Palette.current.accent,
        ) { open(skill) }
    }
}

@Composable
fun SkillPage(skill: Skill, model: SkillsModel, back: () -> Unit) = LibraryPage(skill.title, back, {
    if (!skill.isDraft) GrootSwitch(skill.isOn, if (skill.isOn) "Turn it off, and keep it" else "Turn it on", !model.busy) { model.turn(skill, it) }
    IconButton(Icons.edit, "Change it", enabled = !model.busy) {
        model.writing = SkillText(skill.title, skill.applies, skill.how, skill.id)
    }
    if (!skill.isDraft) IconButton(Icons.trash, "Delete this skill", enabled = !model.busy) { model.delete(skill) }
}) {
    if (skill.isDraft) BoardSheet {
        Detail("Groot worked this out, maybe from what others wrote. ${skill.asks}")
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp, Alignment.End)) {
            GrootButton("Delete", enabled = !model.busy) { model.delete(skill) }
            GrootButton("Keep", ButtonKind.PRIMARY, !model.busy) { model.keep(skill) }
        }
    }
    SkillSheet(skill) {
        Detail(if (skill.isDraft) skill.made else "${skill.summary}\n${skill.made}")
        if (skill.canGoBack) GrootButton("Go Back to the One Before", enabled = !model.busy) { model.goBack(skill) }
    }
    val before = model.changedBy(skill)
    if (before != null) {
        LibraryHeading("How it is now")
        SkillSheet(before)
    }
}

@Composable
private fun SkillSheet(skill: Skill, below: @Composable () -> Unit = {}) = BoardSheet {
    SelectionContainer { Text(skill.applies, style = Typeface.body) }
    Hairline()
    SelectionContainer { Text(skill.how, style = Typeface.body) }
    below()
}

/** Writing one, or changing one. What was typed stays when it was refused, and while you
 * look at something else on the board. */
@Composable
fun SkillEditor(text: SkillText, model: SkillsModel) = LibraryPage(
    if (text.id.isEmpty()) "New skill" else "Change a skill", { model.writing = null },
) {
    BoardSheet {
        LabeledField("What it is for") {
            GrootField(text.title, { model.writing = text.copy(title = it) }, placeholder = "Write the weekly report", label = "What it is for")
        }
        LabeledField("When Groot should use it") {
            GrootField(
                text.applies, { model.writing = text.copy(applies = it) }, placeholder = "When I ask for the weekly report",
                label = "When Groot should use it")
        }
        LabeledField("How it is done") {
            GrootField(text.how, { model.writing = text.copy(how = it) }, label = "How it is done", lines = LINES)
        }
        Detail("Steps, a format, what to watch out for. Never a password: what it says goes to your model provider.")
        Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(8.dp, Alignment.End)) {
            GrootButton("Cancel") { model.writing = null }
            // A draft you put right is one you keep.
            GrootButton(if (model.find(text.id)?.isDraft == true) "Keep" else "Save", ButtonKind.PRIMARY, text.isWhole && !model.busy) {
                model.save(text)
            }
        }
    }
}

private val LINES = 6..14
