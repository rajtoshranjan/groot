// The board's Today: your to-dos, the reminders still to come, what Groot will do later by
// itself, and what it is doing, after the Mac's BoardToday, Todos, Reminders and Tasks. You
// tick, cancel and stop here; adding is a matter of telling Groot.
package dev.groot.android

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import org.json.JSONArray
import org.json.JSONObject

class Todo(sent: JSONObject) {
    val id = sent.text("id")
    val text = sent.text("text")
    val due = sent.textOrNull("due")?.let { Moments.listed(it) }
    val isOverdue = sent.optBoolean("overdue")
}

class Reminder(sent: JSONObject) {
    val id = sent.text("id")
    val text = sent.text("text")
    val at = Moments.listed(sent.text("at"))
    val repeats = !sent.isNull("repeats")
    val rhythm = Moments.rhythm(sent.textOrNull("repeats"), sent.textOrNull("until"))
}

class GrootTask(sent: JSONObject) {
    /** One part of a long task's plan, and what it turned up. */
    class Part(sent: JSONObject) {
        val text = sent.text("text")
        val found = sent.text("found")
        val isBlocked = sent.text("status") == "blocked"
        private val isDone = sent.text("status") == "done"
        val icon get() = if (isDone) Icons.done else if (isBlocked) Icons.blocked else Icons.circle
        val standing get() = if (isDone) "Done" else if (isBlocked) "Blocked" else "To do"
    }

    val id = sent.text("id")
    val title = sent.text("title")
    val updated = sent.text("updated")
    private val status = sent.text("status")
    val notes = sent.objects("notes").map {
        if (it.text("kind") == "correction") "You: ${it.text("text")}" else it.text("text")
    }
    val plan = sent.objects("plan").map(::Part)

    val isOpen = status in setOf("queued", "active", "paused", "background")
    val isInBackground = status == "background"
    val wentWrong = status in setOf("failed", "interrupted")

    /** Where it stands, in words. */
    val standing: String = STANDINGS[status] ?: status
    val icon: ImageVector = when (status) {
        "queued" -> Icons.clock
        "active" -> Icons.playing
        "paused" -> Icons.paused
        "background" -> Icons.working
        "done" -> Icons.done
        "stopped" -> Icons.stopped
        else -> Icons.problem
    }

    private companion object {
        val STANDINGS = mapOf(
            "queued" to "Queued", "active" to "Running", "paused" to "Paused", "background" to "In the background",
            "done" to "Done", "failed" to "Failed", "stopped" to "You stopped it", "interrupted" to "Unfinished",
        )
    }
}

/** One list of Today's, and what went wrong with it. */
class Listing<T>(private val failure: String, private val command: List<String>, private val read: (String) -> T) {
    var content by mutableStateOf<T?>(null)
    var problem by mutableStateOf("")

    suspend fun reload() {
        val output = Groot.run(*command.toTypedArray())
        val found = output.read(read)
        problem = if (found == null) "$failure ${output.error}".trim() else ""
        if (found != null) content = found
    }
}

class TaskBoard(sent: JSONObject) {
    val tasks = sent.objects("tasks").map(::GrootTask)
    val context = sent.objects("context").map { it.text("text") }
}

class TodayModel(app: GrootApp) {
    private val scope: CoroutineScope = app.scope
    val todos = Listing("Couldn't load your list.", listOf("todos", "--json")) { JSONArray(it).objects().map(::Todo) }
    val reminders = Listing("Couldn't load your reminders.", listOf("reminders", "--json")) {
        JSONArray(it).objects().map(::Reminder)
    }
    val scheduled = Listing("Couldn't load what is scheduled.", listOf("schedules", "--json")) {
        JSONObject(it).objects("scheduled").map(::ScheduledTask)
    }
    val tasks = Listing("Couldn't load your tasks.", listOf("tasks", "--json")) { TaskBoard(JSONObject(it)) }
    val leaving = Leaving(scope)
    private val replan: suspend () -> Unit = { Alarms.plan(app) }

    suspend fun reload() = coroutineScope {
        for (list in listOf(todos, reminders, scheduled, tasks)) launch { list.reload() }
    }

    fun done(todo: Todo) = leaving.takeOff(todo.id) {
        val output = Groot.run("todo-done", todo.id)
        todos.reload()
        if (!output.ok) todos.problem = output.error
    }

    fun cancel(reminder: Reminder) = leaving.takeOff(reminder.id) {
        // It may just have been delivered: the list says so.
        Groot.run("reminders", "cancel", reminder.id)
        reminders.reload()
        replan()
    }

    fun cancel(task: ScheduledTask) = leaving.takeOff(task.id) {
        // It may just have been done for the last time: the list says so.
        Groot.run("schedules", "cancel", task.id)
        scheduled.reload()
    }

    /** Does it now, pauses it or goes on with it. */
    fun turn(task: ScheduledTask, how: String) {
        scope.launch {
            val output = Groot.run("schedules", how, task.id)
            scheduled.reload()
            if (!output.ok) scheduled.problem = output.error
        }
    }

    /** Stops one that goes on in the background. */
    fun stop(task: GrootTask) {
        scope.launch {
            // It may just have ended by itself: the list says so.
            Groot.run("tasks", "stop", task.id)
            tasks.reload()
        }
    }
}

@Composable
fun TodayView(model: TodayModel) = LibraryList {
    val todos = model.todos.content
    LibraryHeading("To-dos", todos.orEmpty().count { it.id !in model.leaving })
    Part(model.todos, "Nothing on your list. Tell Groot what you'll do, and it goes here.", todos?.isEmpty()) {
        for (todo in todos.orEmpty()) TodoRow(todo, todo.id in model.leaving, { model.done(todo) }) { model.leaving.undo(todo.id) }
    }
    val reminders = model.reminders.content
    LibraryHeading("Reminders", reminders.orEmpty().count { it.id !in model.leaving })
    Part(model.reminders, "None to come. Say “Remind me to call the bank tomorrow at 5”.", reminders?.isEmpty()) {
        for (reminder in reminders.orEmpty()) {
            ReminderRow(reminder, reminder.id in model.leaving, { model.cancel(reminder) }) { model.leaving.undo(reminder.id) }
        }
    }
    val scheduled = model.scheduled.content
    LibraryHeading("Scheduled", scheduled.orEmpty().count { it.id !in model.leaving })
    Part(model.scheduled, "Nothing to come. Say “Every weekday at 8, tell me which mail needs an answer”.", scheduled?.isEmpty()) {
        for (task in scheduled.orEmpty()) {
            ScheduledRow(task, task.id in model.leaving, { model.turn(task, it) }, { model.cancel(task) }) { model.leaving.undo(task.id) }
        }
    }
    val board = model.tasks.content
    LibraryHeading("Tasks", board?.tasks.orEmpty().count { it.isOpen })
    if (model.tasks.problem.isNotEmpty()) LibraryProblem(model.tasks.problem)
    if (board != null) TaskRows(board, model::stop) else if (model.tasks.problem.isEmpty()) Working()
}

@Composable
private fun Part(list: Listing<*>, none: String, isEmpty: Boolean?, rows: @Composable () -> Unit) {
    if (list.problem.isNotEmpty()) LibraryProblem(list.problem)
    when (isEmpty) {
        true -> LibraryRows { LibraryNote(none) }
        false -> Column(Modifier.onSheet().padding(6.dp)) { rows() }
        null -> if (list.problem.isEmpty()) Working()
    }
}

/** What waits out its Undo is struck through. */
@Composable
fun Leavable(text: String, isLeaving: Boolean) = Text(
    text, style = Typeface.body, color = if (isLeaving) Palette.current.secondary else Palette.current.text,
    textDecoration = if (isLeaving) TextDecoration.LineThrough else null,
)

@Composable
private fun TodoRow(todo: Todo, isTicked: Boolean, done: () -> Unit, undo: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 46.dp).padding(end = 8.dp), verticalAlignment = Alignment.CenterVertically,
) {
    val palette = Palette.current
    Box(
        Modifier.size(Metrics.touch).clickable(role = Role.Checkbox, onClick = if (isTicked) undo else done)
            .semantics { contentDescription = if (isTicked) "Not done after all" else "Mark done: ${todo.text}" },
        Alignment.Center,
    ) { Symbol(if (isTicked) Icons.done else Icons.circle, if (isTicked) palette.accent else palette.secondary, 21.dp) }
    Column(Modifier.weight(1f).padding(vertical = 6.dp)) {
        Leavable(todo.text, isTicked)
        if (!isTicked && todo.due != null) Row(
            horizontalArrangement = Arrangement.spacedBy(4.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            if (todo.isOverdue) Symbol(Icons.problem, palette.problem, 13.dp, "Overdue")
            Detail(todo.due, color = if (todo.isOverdue) palette.problem else palette.secondary)
        }
    }
    if (isTicked) UndoButton(undo)
}

@Composable
private fun ReminderRow(reminder: Reminder, isLeaving: Boolean, cancel: () -> Unit, undo: () -> Unit) = Row(
    Modifier.fillMaxWidth().heightIn(min = 46.dp).padding(start = 12.dp), Arrangement.spacedBy(12.dp), Alignment.CenterVertically,
) {
    Symbol(if (reminder.repeats) Icons.repeats else Icons.bell, if (isLeaving) Palette.current.secondary else Palette.current.accent, 19.dp)
    Column(Modifier.weight(1f).padding(vertical = 6.dp), Arrangement.spacedBy(1.dp)) {
        Leavable(reminder.text, isLeaving)
        Detail(listOfNotNull(reminder.at, reminder.rhythm).joinToString("  ·  "))
    }
    if (isLeaving) UndoButton(undo)
    else IconButton(Icons.close, if (reminder.repeats) "Cancel it and all its repeats" else "Cancel this reminder", onClick = cancel)
}

@Composable
private fun TaskRows(board: TaskBoard, stop: (GrootTask) -> Unit) {
    // What is over is one tap away: most of it is questions that were answered.
    var showsFinished by remember { mutableStateOf(false) }
    val (running, finished) = board.tasks.partition { it.isOpen }
    BoardSheet {
        if (running.isEmpty()) Detail("Nothing going on. What you ask Groot to do shows up here.")
        for (task in running) TaskRow(task, stop)
        if (finished.isNotEmpty()) {
            if (running.isEmpty()) Hairline()
            Disclosure("${finished.size} finished lately", showsFinished) { showsFinished = !showsFinished }
            if (showsFinished) for (task in finished) TaskRow(task, stop)
        }
        if (board.context.isNotEmpty()) {
            Text("Saved for later tasks", style = Typeface.key, color = Palette.current.secondary)
            for (note in board.context) Detail(note)
        }
    }
}

@Composable
private fun TaskRow(task: GrootTask, stop: (GrootTask) -> Unit) = Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
    val palette = Palette.current
    val tint = if (task.wentWrong) palette.problem else if (task.isOpen) palette.accent else palette.secondary
    Box(Modifier.padding(top = 2.dp)) { Symbol(task.icon, tint) }
    Column(Modifier.weight(1f), Arrangement.spacedBy(3.dp)) {
        Text(task.title, style = Typeface.body, color = if (task.isOpen) palette.text else palette.secondary)
        Row {
            Detail(task.standing, color = tint)
            Detail(" · ${task.updated}")
        }
        for (part in task.plan) Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Box(Modifier.padding(top = 2.dp)) {
                Symbol(part.icon, if (part.isBlocked) palette.problem else palette.secondary, 14.dp, part.standing)
            }
            Column {
                Detail(part.text, color = palette.text)
                if (part.found.isNotEmpty()) Detail(part.found)
            }
        }
        for (note in task.notes) Detail(note)
    }
    if (task.isInBackground) GrootButton("Stop", label = "Stop ${task.title}") { stop(task) }
}
