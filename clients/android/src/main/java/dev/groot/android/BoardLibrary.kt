// What the board's lists and pages are made of, after the Mac's BoardLibrary.swift and
// Undoable.swift: a scrolled list, a page opened from it with the way back, rows on one
// sheet, a note, and how a change went.
package dev.groot.android

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.shadow
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** How much of the foot of the screen the panel covers: a list can be scrolled past it. */
val LocalFootRoom = compositionLocalOf { 0.dp }

/** A list of Groot's own that can be changed, and says how a change went. */
abstract class ReportingModel {
    var loaded by mutableStateOf(false)
        protected set
    var busy by mutableStateOf(false)
        protected set
    var failed by mutableStateOf(false)
        protected set
    var message by mutableStateOf("")

    abstract suspend fun reload()

    protected fun fail(text: String) {
        failed = true
        message = text
    }

    /** Runs one command: `doing` while it goes, then `done`, or what went wrong. */
    protected suspend fun change(
        vararg command: String, input: String? = null, doing: String = "", done: (Groot.Output) -> String,
    ): Boolean {
        busy = true
        failed = false
        message = doing
        val output = Groot.run(*command, input = input)
        reload()
        if (output.ok) message = done(output) else fail(output.error)
        busy = false
        return output.ok
    }
}

/** What was taken off a list stays a few seconds, struck through, so Undo can take it back,
 * and is really gone only after that. */
class Leaving(private val scope: CoroutineScope) {
    var ids by mutableStateOf(emptySet<String>())
        private set
    private val waiting = mutableMapOf<String, Job>()

    operator fun contains(id: String) = id in ids

    fun takeOff(id: String, goes: suspend () -> Unit) {
        ids = ids + id
        waiting[id] = scope.launch {
            delay(UNDO)
            waiting.remove(id)
            goes()
            ids = ids - id
        }
    }

    fun undo(id: String) {
        waiting.remove(id)?.cancel()
        ids = ids - id
    }

    private companion object {
        const val UNDO = 4000L
    }
}

@Composable
fun UndoButton(action: () -> Unit) = TextButton("Undo", action)

/** The sheet everything to read on the board lies on. */
@Composable
fun BoardSheet(modifier: Modifier = Modifier, isFresh: Boolean = false, content: @Composable ColumnScope.() -> Unit) =
    Column(modifier.onSheet(isFresh).padding(16.dp), Arrangement.spacedBy(10.dp), content = content)

@Composable
fun Modifier.onSheet(isFresh: Boolean = false): Modifier {
    val palette = Palette.current
    val shape = RoundedCornerShape(Metrics.sheetRadius)
    return fillMaxWidth().clip(shape).background(palette.sheet)
        .border(if (isFresh) 2.dp else 1.dp, if (isFresh) palette.accent else palette.edge, shape)
}

/** A section's list, scrolled as one. */
@Composable
fun LibraryList(problem: String = "", content: @Composable ColumnScope.() -> Unit) = Column(
    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(horizontal = 14.dp)
        .padding(bottom = LocalFootRoom.current + 14.dp),
    Arrangement.spacedBy(14.dp),
) {
    if (problem.isNotEmpty()) LibraryProblem(problem)
    content()
}

/** One thing opened from a list, with the way back and what can be done to it. */
@Composable
fun LibraryPage(
    title: String, back: () -> Unit, trailing: @Composable RowScope.() -> Unit = {}, content: @Composable ColumnScope.() -> Unit,
) = LibraryList {
    Row(Modifier.fillMaxWidth(), Arrangement.spacedBy(4.dp), Alignment.CenterVertically) {
        IconButton(Icons.back, "Back", onClick = back)
        Text(title, Modifier.weight(1f).semantics { heading() }, style = Typeface.lead)
        trailing()
    }
    content()
}

/** The name over a part of a list, how many are in it, and what can be done to it. */
@Composable
fun LibraryHeading(title: String, count: Int = 0, trailing: (@Composable RowScope.() -> Unit)? = null) =
    Row(Modifier.fillMaxWidth().padding(start = 4.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(if (count == 0) title else "$title · $count", Modifier.weight(1f).semantics { heading() }, style = Typeface.title)
        trailing?.invoke(this)
    }

/** Rows of one list, on one sheet. */
@Composable
fun LibraryRows(content: @Composable ColumnScope.() -> Unit) = Column(Modifier.onSheet(), content = content)

@Composable
fun LibraryRow(
    icon: ImageVector, title: String, detail: String, tint: Color = Palette.current.accent, open: () -> Unit,
) = Row(
    Modifier.fillMaxWidth().heightIn(min = 48.dp).clickable(role = Role.Button, onClick = open)
        .padding(horizontal = 14.dp, vertical = 9.dp),
    Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Symbol(icon, tint, 19.dp)
    Column(Modifier.weight(1f), Arrangement.spacedBy(1.dp)) {
        Text(title, style = Typeface.body, maxLines = 2, overflow = TextOverflow.Ellipsis)
        if (detail.isNotEmpty()) Detail(detail, maxLines = 2)
    }
    Symbol(Icons.forward, size = 12.dp)
}

@Composable
fun LibraryNote(text: String) = Detail(text, Modifier.padding(14.dp))

@Composable
fun LibraryProblem(text: String) = Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
    Box(Modifier.padding(top = 1.dp)) { Symbol(Icons.blocked, Palette.current.problem) }
    Detail(text, color = Palette.current.problem)
}

/** One line to type in and the button that takes it. What was typed stays when it was refused. */
@Composable
fun LibraryField(
    prompt: String, button: String, isBusy: Boolean, modifier: Modifier = Modifier, take: suspend (String) -> Boolean,
) {
    var draft by remember { mutableStateOf("") }
    val scope = rememberCoroutineScope()
    val typed = draft.trim()
    fun submit() {
        if (typed.isNotEmpty() && !isBusy) scope.launch { if (take(typed)) draft = "" }
    }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        GrootField(draft, { draft = it }, modifier.weight(1f), prompt, onDone = ::submit)
        GrootButton(button, ButtonKind.PRIMARY, typed.isNotEmpty() && !isBusy, onClick = ::submit)
    }
}

/** In place of a list that hasn't come yet, or couldn't. */
@Composable
fun LibraryWaiting(model: ReportingModel) {
    val scope = rememberCoroutineScope()
    when {
        model.loaded -> Unit
        model.failed -> Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) { LibraryProblem(model.message) }
            GrootButton("Try Again") { scope.launch { model.reload() } }
        }
        else -> Working()
    }
}

/** How a change goes, at the foot of the board. A success leaves by itself. */
@Composable
fun ReportNotice(model: ReportingModel) {
    if (!model.loaded || model.message.isEmpty()) return
    Notice {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Box(Modifier.weight(1f)) { StatusLine(model.busy, model.failed, model.message) }
            if (model.failed) IconButton(Icons.close, "Close") { model.message = "" }
        }
    }
    LaunchedEffect(model.message, model.busy) {
        if (model.busy || model.failed) return@LaunchedEffect
        delay(READING)
        model.message = ""
    }
}

private const val READING = 4000L

/** Something at the foot of the board, over what is on it. */
@Composable
fun Notice(content: @Composable ColumnScope.() -> Unit) {
    val shape = RoundedCornerShape(Metrics.cardRadius)
    Column(
        Modifier.widthIn(max = Metrics.panelWidth).fillMaxWidth().shadow(10.dp, shape).clip(shape)
            .background(Palette.current.sheet).border(1.dp, Palette.current.edge, shape)
            .padding(horizontal = 14.dp, vertical = 8.dp),
        content = content,
    )
}

/** Said in the middle of an empty section. */
@Composable
fun EmptyNote(icon: ImageVector, title: String, text: String) = Box(
    Modifier.fillMaxSize().padding(bottom = LocalFootRoom.current), Alignment.Center,
) {
    Column(Modifier.widthIn(max = 300.dp), Arrangement.spacedBy(8.dp), Alignment.CenterHorizontally) {
        Symbol(icon, Palette.current.accent, 32.dp)
        Text(title, style = Typeface.title)
        Detail(text, align = TextAlign.Center)
    }
}
