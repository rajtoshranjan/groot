// Settings → Privacy, after the Mac's Privacy.swift: what Groot keeps about you, for how
// long, and deleting it. Counts and dates, never what was said.
package dev.groot.android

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
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import java.text.NumberFormat
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

/** One kind of thing Groot keeps. */
class Kept(sent: JSONObject) {
    val id = sent.text("id")
    val title = sent.text("title")
    val what = sent.text("what")
    val keptFor = sent.text("kept_for")
    private val count = if (sent.isNull("count")) null else sent.optInt("count")
    /** The day of the oldest one, as 2026-12-24. */
    private val oldest = sent.textOrNull("oldest")
    /** What deleting it all does; empty when it can't be deleted here. */
    val deleting = sent.text("deleting")
    /** What bringing it back does; empty when there is nothing to bring back. */
    val bringingBack = sent.text("bringing_back")
    /** The user's other devices that have yet to hear of a deletion. */
    val stillOn = sent.texts("still_on")

    /** "214, the oldest from 24 Dec 2026". */
    val amount: String?
        get() {
            if (count == null) return null
            if (count == 0) return "None"
            val number = NumberFormat.getInstance().format(count)
            val day = oldest?.let(Moments::date) ?: return number
            return "$number, the oldest from $day"
        }
}

class PrivacyModel {
    var kept by mutableStateOf(emptyList<Kept>())
        private set
    var loaded by mutableStateOf(false)
        private set
    var busy by mutableStateOf(false)
        private set
    var message by mutableStateOf("")
        private set
    var failed by mutableStateOf(false)
        private set

    suspend fun reload() {
        val output = Groot.run("privacy", "--json")
        kept = output.read { JSONArray(it).objects().map(::Kept) } ?: return fail("Couldn't load what Groot keeps. ${output.error}")
        failed = false
        loaded = true
    }

    suspend fun delete(entry: Kept) {
        busy = true
        failed = false
        message = "Deleting…"
        val output = Groot.run("privacy", "delete", entry.id, "--yes")
        if (output.ok) {
            reload()
            if (!failed) message = "${entry.title} deleted."
        } else fail("Not deleted. ${output.error}")
        busy = false
    }

    suspend fun bringBack() {
        busy = true
        failed = false
        message = "Bringing back…"
        val output = Groot.run("privacy", "bring-back", "--yes")
        if (output.ok) {
            reload()
            if (!failed) message = "Brought back."
        } else fail("Not brought back. ${output.error}")
        busy = false
    }

    private fun fail(text: String) {
        failed = true
        message = text
    }
}

/** Where on the board one kind is looked through and taken away one by one. */
private val PLACES = mapOf(
    "memory" to BoardPlace.ABOUT_YOU, "todos" to BoardPlace.TODAY, "reminders" to BoardPlace.TODAY, "schedules" to BoardPlace.TODAY,
    "made_tools" to BoardPlace.TOOLS, "skills" to BoardPlace.TOOLS, "workspace" to BoardPlace.NOTEBOOK, "replaced" to BoardPlace.REPLACED,
)

@Composable
fun PrivacyPane(model: PrivacyModel, openBoard: (BoardPlace) -> Unit) {
    val scope = rememberCoroutineScope()
    var deleting by remember { mutableStateOf<Kept?>(null) }
    var bringingBack by remember { mutableStateOf<Kept?>(null) }
    LaunchedEffect(Unit) { model.reload() }
    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
        CardTitle("What is kept now")
        Card {
            when {
                model.loaded -> Rows(model.kept) { entry -> KeptRow(entry, model.busy, openBoard, { bringingBack = entry }) { deleting = entry } }
                model.failed -> NoAnswer { scope.launch { model.reload() } }
                else -> Box(Modifier.padding(14.dp)) { Working() }
            }
        }
        Row(Modifier.padding(4.dp), Arrangement.spacedBy(6.dp)) {
            Symbol(Icons.hidden, size = 16.dp)
            Detail("Never kept: what Groot typed into a field for you, and pictures of a screen.")
        }
    }
    bringingBack?.let { entry ->
        BringBack(entry, { bringingBack = null }) {
            bringingBack = null
            scope.launch { model.bringBack() }
        }
    }
    deleting?.let { entry ->
        GrootAlert("Delete ${entry.title.lowercase()}?", "${entry.deleting} This can't be undone.", { deleting = null }) {
            Buttons {
                GrootButton("Cancel") { deleting = null }
                GrootButton("Delete", ButtonKind.DESTRUCTIVE) {
                    deleting = null
                    scope.launch { model.delete(entry) }
                }
            }
        }
    }
}

/** Asked before what was here is added again. */
@Composable
private fun BringBack(entry: Kept, dismiss: () -> Unit, yes: () -> Unit) =
    GrootAlert("Bring back what was here?", entry.bringingBack, dismiss) {
        Buttons {
            GrootButton("Cancel", onClick = dismiss)
            GrootButton("Bring Back", ButtonKind.PRIMARY, onClick = yes)
        }
    }

/** In place of a list the service didn't give. */
@Composable
fun NoAnswer(retry: () -> Unit) = Row(
    Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically,
) {
    Detail("Groot's service didn't answer.", Modifier.weight(1f))
    GrootButton("Try Again", onClick = retry)
}

@Composable
private fun KeptRow(
    entry: Kept, isBusy: Boolean, openBoard: (BoardPlace) -> Unit, bringBack: () -> Unit, delete: () -> Unit,
) = Column(
    Modifier.fillMaxWidth().padding(horizontal = 14.dp, vertical = 11.dp), Arrangement.spacedBy(3.dp),
) {
    Text(entry.title, style = Typeface.body)
    Detail(entry.what)
    entry.amount?.let { Fact("Now", it) }
    Fact("Kept", entry.keptFor)
    if (entry.stillOn.isNotEmpty()) Fact("Not deleted yet on", "${entry.stillOn.joinToString(", ")}, until it is back")
    val place = PLACES[entry.id]
    Buttons {
        if (entry.bringingBack.isNotEmpty())
            GrootButton("Bring Back…", enabled = !isBusy, label = "Bring back ${entry.title}", onClick = bringBack)
        if (place != null) GrootButton("Show on the Board", label = "Show ${entry.title} on the board") { openBoard(place) }
        else if (entry.deleting.isNotEmpty()) GrootButton("Delete…", enabled = !isBusy, label = "Delete ${entry.title}", onClick = delete)
    }
}

@Composable
private fun Fact(name: String, text: String) = Text(
    buildAnnotatedString {
        withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append(name) }
        append("  $text")
    },
    color = Palette.current.secondary, style = Typeface.detail)
